"""Tests del scraper de Eneba (stdlib unittest, sin dependencias extra).

    python -m unittest discover -s scrapers -p "test_*.py"

Cubren las funciones puras: selección del precio de checkout, armado del
snippet y parseo del catálogo. NO tocan la red.
"""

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


if __name__ == "__main__":
    unittest.main()
