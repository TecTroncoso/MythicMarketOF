"""Tests del scraper de Eneba (stdlib unittest, sin dependencias extra).

    python -m unittest discover -s scrapers -p "test_*.py"

Cubren las funciones puras: selección del precio de checkout, armado del
snippet y parseo del catálogo. NO tocan la red.
"""

import json
import os
import sys
import unittest
from pathlib import Path

# El módulo lee el .env al importarse y exige credenciales: para los tests
# alcanza con valores ficticios (no se usa la red).
os.environ.setdefault("SCRAPINGANT_API_KEY", "test-key")
os.environ.setdefault("ENEBA_USER_ID", "12345678")
os.environ.setdefault("ENEBA_ZONE_ID", "1234")

sys.path.insert(0, str(Path(__file__).resolve().parent))

import eneba_mlbb as scraper  # noqa: E402


class SelectCheckoutPriceTests(unittest.TestCase):
    def test_prefers_payable_in_requested_currency(self):
        rec = {
            "attempts": [
                {
                    "provider": "payrails_card",
                    "payable": {"amount": 165, "currency": "USD"},
                    "displayable": {"amount": 170, "currency": "USD"},
                }
            ],
            "cartCashback": {"amount": 13, "currency": "USD"},
        }

        price, cashback, source, provider = scraper.select_checkout_price(rec, "USD")

        self.assertEqual(price, "1.65")
        self.assertEqual(cashback, "0.13")
        self.assertEqual(source, "payable")
        self.assertEqual(provider, "payrails_card")

    def test_uses_displayable_when_gateway_settles_in_another_currency(self):
        rec = {
            "attempts": [
                {
                    "provider": "dlocal_pix",
                    "payable": {"amount": 983, "currency": "BRL"},
                    "displayable": {"amount": 165, "currency": "USD"},
                }
            ],
            "cartCashback": {"amount": 13, "currency": "USD"},
        }

        price, cashback, source, provider = scraper.select_checkout_price(rec, "USD")

        self.assertEqual(price, "1.65")
        self.assertEqual(cashback, "0.13")
        self.assertEqual(source, "displayable")
        self.assertEqual(provider, "dlocal_pix")

    def test_falls_back_to_displayable_when_gateway_settles_elsewhere(self):
        rec = {
            "attempts": [
                {
                    "provider": "ebanx_mercadopago_wallet",
                    "payable": {"amount": 984, "currency": "BRL"},
                    "displayable": {"amount": 260403, "currency": "ARS"},
                }
            ],
            "cartCashback": {"amount": 19799, "currency": "ARS"},
        }

        price, cashback, source, provider = scraper.select_checkout_price(rec, "ARS")

        self.assertEqual(price, "2604.03")
        self.assertEqual(cashback, "197.99")
        self.assertEqual(source, "displayable")
        self.assertEqual(provider, "ebanx_mercadopago_wallet")

    def test_returns_empty_when_no_price_in_requested_currency(self):
        rec = {
            "attempts": [
                {
                    "provider": "payrails_card",
                    "payable": {"amount": 165, "currency": "USD"},
                    "displayable": {"amount": 165, "currency": "USD"},
                }
            ]
        }

        self.assertEqual(scraper.select_checkout_price(rec, "EUR"), ("", "", "", ""))

    def test_returns_empty_without_attempts(self):
        self.assertEqual(scraper.select_checkout_price({}, "USD"), ("", "", "", ""))

    def test_prefers_attempt_cashback_when_it_matches_currency(self):
        rec = {
            "attempts": [
                {
                    "provider": "payrails_card",
                    "payable": {"amount": 115, "currency": "EUR"},
                    "displayable": {"amount": 115, "currency": "EUR"},
                    "cashback": {"amount": 16, "currency": "EUR"},
                }
            ],
            "cartCashback": {"amount": 12, "currency": "EUR"},
        }

        _, cashback, _, _ = scraper.select_checkout_price(rec, "EUR")

        self.assertEqual(cashback, "0.16")


class SnippetTests(unittest.TestCase):
    def test_snippet_has_no_placeholders_left(self):
        assets = {
            "version": "test-version",
            "hashes": {
                "AddToCart": "hash-add",
                "RemoveFromCart": "hash-remove",
                "GetAllPayments": "hash-payments",
                "SelectPaymentProvider": "hash-select",
                "UpdateCartShopCurrency": "hash-currency",
            },
        }
        tasks = [{"slug": "pack-slug", "name": "Pack", "currency": "USD"}]

        snippet = scraper.build_checkout_snippet(assets, tasks)

        for placeholder in ("__HASHES__", "__VERSION__", "__TASKS__", "__PREF__", "__EXTRA__", "__MAXP__"):
            self.assertNotIn(placeholder, snippet)
        self.assertIn("pack-slug", snippet)
        self.assertIn("hash-select", snippet)
        self.assertIn("test-version", snippet)

    def test_snippet_uses_brazil_context_and_updates_shop_currency(self):
        assets = {
            "version": "v",
            "hashes": {
                "AddToCart": "a",
                "RemoveFromCart": "r",
                "GetAllPayments": "g",
                "SelectPaymentProvider": "s",
                "UpdateCartShopCurrency": "u",
            },
        }

        snippet = scraper.build_checkout_snippet(assets, [])

        self.assertIn('country: "BR"', snippet)
        self.assertIn("UpdateCartShopCurrency", snippet)
        self.assertIn("SelectPaymentProvider", snippet)
        self.assertIn("payablePrice", snippet)
        self.assertIn("displayablePrice", snippet)

    def test_snippet_quotes_providers_without_getallpayments_first(self):
        """GetAllPayments falla intermitentemente (PersistedQueryNotFound): la
        cotización tiene que salir de SelectPaymentProvider directamente."""
        assets = {
            "version": "v",
            "hashes": {
                "AddToCart": "a",
                "RemoveFromCart": "r",
                "GetAllPayments": "g",
                "SelectPaymentProvider": "s",
                "UpdateCartShopCurrency": "u",
            },
        }

        snippet = scraper.build_checkout_snippet(assets, [])

        first_select = snippet.index('gql("SelectPaymentProvider"')
        first_get_all = snippet.index('gql("GetAllPayments"')
        self.assertLess(first_select, first_get_all)
        # Las pasarelas preferidas están inline (no se descubren por red).
        self.assertIn("payrails_card", snippet)
        self.assertIn("ebanx_mercadopago_wallet", snippet)

    def test_snippet_operation_order_matches_real_checkout(self):
        """La moneda de tienda se fija antes de tocar el carrito y la pasarela
        se elige después del AddToCart: ese orden es el que produce el precio real."""
        assets = {
            "version": "v",
            "hashes": {
                "AddToCart": "a",
                "RemoveFromCart": "r",
                "GetAllPayments": "g",
                "SelectPaymentProvider": "s",
                "UpdateCartShopCurrency": "u",
            },
        }

        snippet = scraper.build_checkout_snippet(assets, [])

        order = [
            snippet.index('gql("UpdateCartShopCurrency"'),
            snippet.index('gql("RemoveFromCart"'),
            snippet.index('gql("AddToCart"'),
            # quote() encapsula el SelectPaymentProvider: se invoca tras el add.
            snippet.index("await quote(rec, cur, id"),
        ]
        self.assertEqual(order, sorted(order))

    def test_snippet_is_valid_javascript(self):
        """Si Node está disponible, valida la sintaxis del snippet generado."""
        import shutil
        import subprocess
        import tempfile

        node = shutil.which("node")
        if not node:
            self.skipTest("node no está instalado")

        assets = {
            "version": "v",
            "hashes": {
                "AddToCart": "a",
                "RemoveFromCart": "r",
                "GetAllPayments": "g",
                "SelectPaymentProvider": "s",
                "UpdateCartShopCurrency": "u",
            },
        }
        snippet = scraper.build_checkout_snippet(
            assets, [{"slug": "pack-slug", "name": "Pack", "currency": "USD"}]
        )

        with tempfile.NamedTemporaryFile("w", suffix=".mjs", delete=False, encoding="utf-8") as f:
            f.write(snippet)
            path = f.name
        result = subprocess.run([node, "--check", path], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)


class CatalogParsingTests(unittest.TestCase):
    def test_parse_offers_converts_money_to_units(self):
        nodes = [
            {
                "name": "78 Diamonds + 8 Bonus",
                "price": {"amount": 145, "currency": "USD"},
                "cashback": {"percent": 10},
            }
        ]

        offers = scraper.parse_offers(nodes)

        self.assertEqual(offers["78 Diamonds + 8 Bonus"]["Precio_Catalogo"], "1.45")
        self.assertEqual(offers["78 Diamonds + 8 Bonus"]["Cashback_%"], "10")

    def test_parse_offers_skips_nodes_without_price(self):
        nodes = [{"name": "Sin precio", "price": None}]

        self.assertEqual(scraper.parse_offers(nodes), {})


class FormatTests(unittest.TestCase):
    def test_fmt_cents(self):
        self.assertEqual(scraper._fmt_cents(267390), "2673.90")
        self.assertEqual(scraper._fmt_cents(165), "1.65")


class CreditBudgetTests(unittest.TestCase):
    def test_estimate_run_credits_counts_one_request_per_batch(self):
        # 10 paquetes x 3 monedas = 30 cotizaciones -> 4 lotes de 8.
        self.assertEqual(scraper.estimate_run_credits(30), 4 * 125)
        self.assertEqual(scraper.estimate_run_credits(8), 125)
        self.assertEqual(scraper.estimate_run_credits(9), 2 * 125)
        self.assertEqual(scraper.estimate_run_credits(0), 0)


# ---------------------------------------------------------------------------
# Orquestación de main(): sin red, con el motor de checkout mockeado.
# ---------------------------------------------------------------------------
class MainFlowTests(unittest.TestCase):
    PACKS = [f"Pack {i}" for i in range(1, 11)]

    def setUp(self):
        import tempfile
        from unittest.mock import patch

        self.tmp = tempfile.TemporaryDirectory()
        self.output = str(Path(self.tmp.name) / "results.json")
        self.assets = {"version": "v", "hashes": {op: f"h-{op}" for op in scraper.CART_OPS},
                       "hash": "h-ProductNoCache"}
        self.nodes = [
            {"name": name, "slug": f"slug-{i}", "price": {"amount": 100 + i, "currency": "USD"},
             "cashback": {"percent": 10}}
            for i, name in enumerate(self.PACKS)
        ]
        self.patches = [
            patch.object(scraper, "get_operation_assets", return_value=self.assets),
            patch.object(scraper, "fetch_offers_direct", return_value=self.nodes),
            patch.object(scraper, "get_credits_remaining", return_value=100000),
            patch.object(scraper, "OUTPUT_FILE", self.output),
            patch.object(scraper, "CHECKOUT_DELAY", 0),
        ]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def _fake_batch(self, assets, batch, page_url=None):
        packs = {}
        for task in batch:
            cur = task["currency"]
            amount = 165 if cur == "USD" else (260403 if cur == "ARS" else 115)
            packs.setdefault(task["slug"], {})[cur] = {
                "cartTotal": {"amount": 126, "currency": cur},
                "cartCashback": {"amount": 13, "currency": cur},
                "attempts": [{
                    "provider": "payrails_card",
                    "payable": {"amount": amount, "currency": cur},
                    "displayable": {"amount": amount, "currency": cur},
                    "cashback": {"amount": 13, "currency": cur},
                }],
            }
        return {"packs": packs, "geo": {"country": "BR", "ip": "1.2.3.4"}, "log": []}

    def test_full_run_writes_all_checkout_prices(self):
        from unittest.mock import patch

        with patch.object(scraper, "run_checkout_batch", side_effect=self._fake_batch) as engine:
            code = scraper.main()

        self.assertEqual(code, 0)
        self.assertEqual(engine.call_count, 4)  # 30 cotizaciones / lotes de 8
        data = json.loads(Path(self.output).read_text(encoding="utf-8"))
        self.assertEqual(len(data["results"]), 10)
        for row in data["results"]:
            for cur in ("ARS", "USD", "EUR"):
                self.assertTrue(row[f"Precio_Checkout_{cur}"], row["Paquete"])
                self.assertEqual(row[f"Checkout_Origen_{cur}"], "payable")

    def test_run_aborts_when_balance_is_insufficient(self):
        from unittest.mock import patch

        with patch.object(scraper, "get_credits_remaining", return_value=100), \
                patch.object(scraper, "run_checkout_batch", side_effect=self._fake_batch) as engine:
            code = scraper.main()

        self.assertEqual(code, 1)
        engine.assert_not_called()
        self.assertFalse(Path(self.output).exists())

    def test_quota_exhausted_stops_without_more_requests(self):
        from unittest.mock import patch

        calls = {"n": 0}

        def failing(*args, **kwargs):
            calls["n"] += 1
            raise scraper.QuotaExhaustedError("sin saldo")

        with patch.object(scraper, "run_checkout_batch", side_effect=failing):
            code = scraper.main()

        self.assertEqual(code, 1)
        # Una sola llamada: no se queman reintentos cuando el saldo se acabó.
        self.assertEqual(calls["n"], 1)
        self.assertFalse(Path(self.output).exists())

    def test_infra_error_aborts_run_immediately(self):
        """Un error TLS/red contra ScrapingAnt no se reintenta 36 veces."""
        from unittest.mock import patch

        calls = {"n": 0}

        def failing(*args, **kwargs):
            calls["n"] += 1
            raise scraper.ScrapingAntInfraError("SSL: CERTIFICATE_VERIFY_FAILED")

        with patch.object(scraper, "run_checkout_batch", side_effect=failing):
            code = scraper.main()

        self.assertEqual(code, 1)
        self.assertEqual(calls["n"], 1)
        self.assertFalse(Path(self.output).exists())


    def test_partial_run_does_not_write_snapshot(self):
        from unittest.mock import patch

        def partial(assets, batch, page_url=None):
            data = self._fake_batch(assets, batch, page_url)
            # Sólo la primera tarea del lote cotiza: el resto queda vacío.
            keep = batch[0]
            data["packs"] = {keep["slug"]: data["packs"][keep["slug"]]}
            return data

        with patch.object(scraper, "run_checkout_batch", side_effect=partial):
            code = scraper.main()

        self.assertEqual(code, 1)
        self.assertFalse(Path(self.output).exists())


class TlsContextTests(unittest.TestCase):
    def test_ssl_context_uses_certifi_bundle(self):
        """El runner de CI tiene el almacén de CA del sistema vencido: el
        contexto TLS del scraper tiene que salir del bundle de certifi."""
        import certifi

        self.assertTrue(Path(certifi.where()).exists())
        self.assertGreater(len(scraper.SSL_CONTEXT.get_ca_certs()), 0)


if __name__ == "__main__":
    unittest.main()
