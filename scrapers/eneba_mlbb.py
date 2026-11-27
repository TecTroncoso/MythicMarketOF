#!/usr/bin/env python3
"""
Eneba ML Diamonds Scraper - Checkout Multi-Moneda (ARS, USD, EUR) vía ScrapingAnt (Brasil)
- Catálogo (Cat): Precio de lista íntegro (sin restar cashback). Es el precio que
  publica la web de Eneba (JSON-LD `lowPrice` de la PDP coincide exactamente).
- Checkout (Chk): Total REAL que cobra Eneba en el checkout (campo `payablePrice`
  de `SelectPaymentProvider`), ya con el método de pago elegido y sin restar cashback.
- Cashback (%): Dato informativo de recompensa en cuenta.

POR QUÉ UNA SESIÓN DE NAVEGADOR Y NO UN PROXY HTTP
-------------------------------------------------
El carrito de Eneba vive atado a la sesión (cookies) Y a la IP: entre peticiones
el proxy rota de IP y el carrito vuelve vacío. Además el precio final sólo
aparece tras `SelectPaymentProvider`. Por eso todo el flujo se ejecuta dentro de
UN único request de la API de ScrapingAnt (js_snippet): un navegador, una IP,
una sesión. El flujo es:
    UpdateCartShopCurrency -> RemoveFromCart -> AddToCart -> SelectPaymentProvider
`GetAllPayments` NO se usa en el camino principal: esa query falla de forma
intermitente con `PersistedQueryNotFound` (el registro APQ de Eneba es
inconsistente entre edges del CDN) y dejaba el 70% de las cotizaciones vacías.
Sólo queda como respaldo si las pasarelas conocidas no cotizan.

POR QUÉ RESIDENTIAL Y NO DATACENTER
-----------------------------------
El pool `datacenter` con `proxy_country=BR` de ScrapingAnt devuelve IPs del rango
130.193.3.x que Eneba geolocaliza en NUEVA YORK (EE.UU.): el checkout sale con
precios, impuestos y métodos de pago de EE.UU. (la web incluso avisa "Can't be
activated in United States of America"). Con `residential` la IP sí es de Brasil
(verificado:BR/GO, BR/RJ, BR/SP, BR/MG, BR/RS...).

MODOS DE EJECUCIÓN
------------------
- `scrapingant` (default): navegador en Brasil vía ScrapingAnt, 125 créditos por
  request. Es el modo de GitHub Actions.
- `direct` (opcional, `ENEBA_SCRAPE_MODE=direct`): mismo flujo GraphQL desde la
  IP local, sin gastar créditos. Sirve para mirar precios en local; cotiza con
  la región de tu IP, no con Brasil.
"""

from __future__ import annotations

import base64
import json
import logging
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Tuple

from curl_cffi import requests as curl_requests


# El proyecto: raíz del repo (la carpeta que contiene este /scrapers).
PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _load_dotenv() -> None:
    """Carga KEY=VALUE del .env en la raíz del proyecto sin pisar variables ya definidas."""
    env_path = PROJECT_ROOT / ".env"
    if not env_path.exists():
        return
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


_load_dotenv()


def _require_env(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise RuntimeError(f"Falta la variable {name} en el archivo .env")
    return value


# ===========================================================================
#  CONFIGURACIÓN PRINCIPAL (DESDE .env)
# ===========================================================================

# 1. Motor del checkout
#    "scrapingant": sesión de navegador en Brasil vía ScrapingAnt (gasta créditos,
#                   reproduce lo que ves con VPN de Brasil).
#    "direct":      mismo flujo GraphQL desde TU IP, sin proxy y SIN gastar
#                   créditos (ideal para mirar precios en local).
SCRAPE_MODE = os.environ.get("ENEBA_SCRAPE_MODE", "scrapingant").strip().lower()

# 2. ScrapingAnt (solo se usa en modo "scrapingant")
SCRAPINGANT_API_KEY = os.environ.get("SCRAPINGANT_API_KEY", "").strip()
# `datacenter` + proxy_country=BR devuelve IPs que Eneba geolocaliza en EE.UU.
# (ver docstring). `residential` cuesta 125 créditos por request con navegador.
SCRAPINGANT_PROXY_TYPE = "residential"
SCRAPINGANT_API_URL = "https://api.scrapingant.com/v2/general"
# ScrapingAnt impone 60 s como máximo de ejecución en requests con navegador.
SCRAPE_TIMEOUT = 60
# Coste por request de navegador + proxy residential (ver docs de ScrapingAnt).
# Una corrida completa (10 paquetes x 3 monedas) =~ 5 requests = ~625 créditos.
SCRAPINGANT_CREDIT_COST = 125
SCRAPINGANT_USAGE_URL = "https://api.scrapingant.com/v2/usage"
# Cotizaciones (paquete+moneda) por request. Cada request = 1 navegador = 1 IP =
# 1 sesión de carrito. Con ~5 llamadas GraphQL por cotización, 8 caben de sobra
# en el límite de 60 s de ScrapingAnt.
SCRAPE_BATCH_SIZE = 8
# Pasarelas a probar por cotización antes de caer al respaldo (GetAllPayments).
CHECKOUT_PROVIDER_ATTEMPTS = 2
# Techo de requests de ScrapingAnt por corrida: evita quemar el saldo con
# reintentos cuando Eneba o el proxy están fallando (1 request = 125 créditos).
SCRAPE_MAX_REQUESTS = int(os.environ.get("ENEBA_SCRAPE_MAX_REQUESTS", "10"))

# 3. Credenciales de juego para la FASE 2 (Buy Now)
ENEBA_USER_ID = _require_env("ENEBA_USER_ID")   # Tu User ID de ML (ej: "12345678")
ENEBA_ZONE_ID = _require_env("ENEBA_ZONE_ID")   # Tu Zone ID de ML (ej: "1234")
SIMULATE_CHECKOUT = True

# 4. Monedas a procesar (ARS = precio de Argentina, consultado desde Brasil)
CURRENCIES = [
    c.strip().upper()
    for c in os.environ.get("ENEBA_CURRENCIES", "ARS,USD,EUR").split(",")
    if c.strip()
]

# 5. Ajustes de ejecución
CHECKOUT_LIMIT = int(os.environ.get("ENEBA_CHECKOUT_LIMIT", "0") or 0)  # 0 = todos los paquetes
CHECKOUT_MAX_ATTEMPTS = 3                 # Máx. reintentos por request de ScrapingAnt
CHECKOUT_DELAY = 1.0                      # Pausa (seg) entre lotes para no saturar la cola
IMPERSONATE = "chrome120"
HTTP_TIMEOUT = 30
MAX_RETRIES = 3
OUTPUT_FILE = str(PROJECT_ROOT / "scrapers" / "output" / "ml_diamonds_results.json")

# ===========================================================================
#  PARÁMETROS DE ENEBA
# ===========================================================================
TARGET_URL = "https://www.eneba.com/top-up-ml-diamonds-global"
SLUG = "top-up-ml-diamonds-global"
GRAPHQL_ENDPOINT = "https://graphql.eneba.com/graphql/"

# NOTA: no hay bundle de respaldo. Un build viejo tiene hashes APQ que el
# servidor ya no reconoce y la corrida saldría vacía (ver get_operation_assets).

CART_OPS = (
    "ProductNoCache",
    "AddToCart",
    "GetCart",
    "RemoveFromCart",
    "GetAllPayments",
    "SelectPaymentProvider",
    "UpdateCartShopCurrency",
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-7s | %(message)s",
    datefmt="%H:%M:%S",
    handlers=[logging.StreamHandler(sys.stdout)],
)
log = logging.getLogger("eneba_scraper")


def _get_direct(url: str, attempts: int = 3) -> str:
    """GET con reintentos cortos: Eneba/Cloudflare devuelve 52x de forma transitoria."""
    last_error: Exception | None = None
    for attempt in range(1, attempts + 1):
        try:
            s = curl_requests.Session(impersonate=IMPERSONATE)
            r = s.get(url, timeout=HTTP_TIMEOUT, headers={"Accept-Language": "en-US,en;q=0.9"})
            if r.status_code != 200:
                raise RuntimeError(f"HTTP {r.status_code} al descargar {url}")
            return r.text
        except Exception as e:
            last_error = e
            if attempt < attempts:
                time.sleep(1.5 * attempt)
    raise RuntimeError(str(last_error))


def get_operation_assets() -> Dict[str, Any]:
    log.info("[BOOT] Extrayendo bundles dinámicos de Eneba en directo...")
    main_src = None
    pep_src = None

    try:
        html = _get_direct(TARGET_URL)
        candidates = re.findall(r'(https://static\.eneba\.games/[^\s"\'<>]+\.bundle\.js)', html)
        for url in candidates:
            filename = url.split("/")[-1]
            if filename.startswith("main.") and not filename.startswith("runtime~"):
                src = _get_direct(url)
                if '"ProductNoCache"' in src:
                    main_src = src
                    log.info(f"  OK Bundle principal activo: {filename}")
                    break

        part_candidates = re.findall(r'(https://static\.eneba\.games/[^\s"\'<>]+\.part\.js)', html)
        for url in part_candidates:
            if "ProductEntryPage" in url:
                pep_src = _get_direct(url)
                break
    except Exception as e:
        # NO caemos a un bundle viejo: sus hashes APQ ya no están registrados en
        # el servidor y TODAS las operaciones fallarían (corrida larga y vacía).
        raise RuntimeError(
            f"No se pudo extraer el bundle activo de Eneba ({e}). "
            "Reintentá en unos segundos; no se usan hashes de un build viejo."
        ) from e

    if not main_src:
        raise RuntimeError(
            "La PDP descargó pero no se encontró el bundle principal con ProductNoCache; "
            "Eneba pudo cambiar la estructura de la página."
        )

    mv = re.search(r"eneba:www@([\d\-]+)", main_src)
    version = mv.group(1) if mv else "unknown"

    hashes: Dict[str, str] = {}
    for op in CART_OPS:
        mh = re.search(rf'"{op}"\s*:\s*"([^"]+)"', main_src)
        if not mh and pep_src:
            mh = re.search(rf'"{op}"\s*:\s*"([^"]+)"', pep_src)
        if not mh:
            raise RuntimeError(f"Hash APQ no encontrado para: {op}")
        hashes[op] = mh.group(1)

    return {
        "version": version,
        "hashes": hashes,
        "hash": hashes["ProductNoCache"],
    }


def _money(node_money):
    if not node_money or node_money.get("amount") is None:
        return None
    return round(float(node_money["amount"]) / 100.0, 2)


def fetch_offers_direct(assets: Dict[str, Any], currency: str) -> List[Dict[str, Any]]:
    payload = {
        "operationName": "ProductNoCache",
        "variables": {
            "slug": SLUG,
            "preferredMerchantSlug": None,
            "context": {"country": "BR", "language": "en", "region": "brazil"},
            "packContext": {"country": "BR", "language": "en", "region": "brazil"},
            "language": "en",
            "currency": currency,
            "abTests": [],
            "isProductVariantSearch": True,
            "source": None,
            "isCheapestAuctionIncluded": False,
            "loadCoinsValue": True,
        },
        "extensions": {"persistedQuery": {"sha256Hash": assets["hash"], "version": 1}},
    }
    headers = {
        "Accept": "application/json",
        "Content-Type": "application/json",
        "x-version": assets["version"],
        "Origin": "https://www.eneba.com",
        "Referer": TARGET_URL,
    }

    s = curl_requests.Session(impersonate=IMPERSONATE)
    for attempt in range(1, MAX_RETRIES + 1):
        try:
            r = s.post(GRAPHQL_ENDPOINT, json=payload, headers=headers, timeout=HTTP_TIMEOUT)
            data = r.json()
            auctions = (data.get("data") or {}).get("productNoCache", {}).get("auctions", {}).get("edges", [])
            if auctions:
                return [e["node"] for e in auctions]
        except Exception as e:
            if attempt == MAX_RETRIES:
                raise RuntimeError(f"Fallo catálogo en {currency}: {e}")
            time.sleep(1)
    return []


def parse_offers(nodes: List[Dict[str, Any]]) -> Dict[str, Dict[str, str]]:
    out = {}
    for n in nodes:
        name = (n.get("name") or "").strip()
        price = _money(n.get("price"))
        if not name or price is None:
            continue
        cb_obj = n.get("cashback") or {}
        cb_pct = cb_obj.get("percent")
        # PRECIO DE CATÁLOGO PURO (sin descontar cashback)
        out[name] = {
            "Precio_Catalogo": f"{price:.2f}",
            "Cashback_%": f"{cb_pct:g}" if isinstance(cb_pct, (int, float)) else "",
        }
    return out


# ===========================================================================
#  FASE 2: CHECKOUT REAL EN BRASIL (1 request = 1 navegador = 1 IP)
# ===========================================================================
# El snippet corre DENTRO de la página de Eneba (mismo origen, mismas cookies) y
# ejecuta el flujo completo del checkout: RemoveFromCart -> AddToCart ->
# GetAllPayments -> SelectPaymentProvider. El resultado vuelve embebido en el
# HTML como Base64 (evita que el escapado de comillas/acentos rompa el parseo).
CHECKOUT_SNIPPET = r"""
const H = __HASHES__;
const VER = "__VERSION__";
const CTX = { country: "BR", language: "en", region: "brazil" };
const TASKS = __TASKS__;
const PREF = __PREF__;
const MAXP = __MAXP__;
const EXTRA = __EXTRA__;
const GQL_URL = "https://graphql.eneba.com/graphql/";
const out = { packs: {}, methods: {}, log: [], geo: null, shopCurrency: null };

function dump() {
  const b64 = btoa(unescape(encodeURIComponent(JSON.stringify(out))));
  let pre = document.getElementById("__diag");
  if (!pre) { pre = document.createElement("pre"); pre.id = "__diag"; document.body.appendChild(pre); }
  pre.textContent = "@@B64@@" + b64 + "@@ENDB64@@";
}
const sleep = ms => new Promise(r => setTimeout(r, ms));

async function gql(op, variables, tries) {
  tries = tries || 5;
  for (let i = 0; i < tries; i++) {
    try {
      const r = await fetch(GQL_URL, {
        method: "POST", credentials: "include",
        headers: { "Content-Type": "application/json", "Accept": "application/json", "x-version": VER },
        body: JSON.stringify({ operationName: op, variables: variables,
          extensions: { persistedQuery: { sha256Hash: H[op], version: 1 } } }),
      });
      const txt = await r.text();
      let j = null;
      try { j = JSON.parse(txt); } catch (e) { out.log.push(op + " respuesta no-JSON " + r.status); return null; }
      const errs = (j.errors || []).map(e => e.message || "").join(" | ");
      // El registro APQ de Eneba es inconsistente entre edges del CDN: el mismo
      // hash existe en unos y no en otros, así que "PersistedQueryNotFound" se
      // resuelve reintentando con backoff + jitter (no es un error definitivo).
      if (errs.indexOf("PersistedQueryNotFound") >= 0) {
        await sleep(400 * (i + 1) + Math.floor(Math.random() * 600));
        continue;
      }
      if (j.errors) out.log.push(op + " -> " + errs);
      return j;
    } catch (e) {
      out.log.push(op + " error de red: " + String(e));
      await sleep(500);
    }
  }
  out.log.push(op + " fallo persistente");
  return null;
}

const money = m => (m && m.amount !== undefined) ? { amount: m.amount, currency: m.currency } : null;

// Cotiza UNA pasarela y devuelve true si dio un importe en la moneda pedida.
// No hace falta consultar GetAllPayments: SelectPaymentProvider responde con el
// carrito completo aunque no se haya listado antes las pasarelas disponibles.
async function quote(rec, cur, id, title) {
  const sp = await gql("SelectPaymentProvider", {
    input: { paymentType: "PAYMENT_GATEWAY", paymentMethod: id, currency: cur },
  });
  let usable = false;
  try {
    const c = sp.data.selectPaymentProvider.cart;
    const item = (c.items || [{}])[0] || {};
    const payable = money(c.payablePrice);
    const displayable = money(c.displayablePrice);
    usable = (payable && payable.currency === cur) || (displayable && displayable.currency === cur);
    rec.attempts.push({
      provider: id, type: "", title: title || id,
      payable: payable,
      displayable: displayable,
      total: money(c.totalPrice),
      units: money(c.unitsTotalPrice),
      base: money(item.unitPrice),
      cashback: money(c.cashbackPrice),
      countItems: c.countItems,
    });
  } catch (e) {
    rec.attempts.push({ provider: id, error: (sp.errors && sp.errors.map(x => x.message).join(" | ")) || String(e) });
  }
  dump();
  return usable;
}

try {
  try {
    const g = await (await fetch("https://ipinfo.io/json", { mode: "cors" })).json();
    out.geo = { ip: g.ip, country: g.country, region: g.region, city: g.city };
  } catch (e) { out.geo = { error: String(e) }; }

  let shopCur = null;
  const t0 = Date.now();
  out.timing = [];

  for (const task of TASKS) {
    const cur = task.currency;
    const key = task.slug;
    if (!out.packs[key]) out.packs[key] = {};
    const rec = out.packs[key][cur] = { attempts: [] };

    // 1) Moneda de la tienda: sin esto Eneba mezcla precios (USD/EUR/ARS/BRL)
    //    con tipos de cambio distintos según el pedido y el resultado no es
    //    reproducible. Se fija antes de tocar el carrito.
    if (shopCur !== cur) {
      const up = await gql("UpdateCartShopCurrency", {
        input: { currency: cur }, context: CTX, abTests: [],
      });
      const ok = ((up || {}).data || {}).updateCartShopCurrency;
      if (!ok || !ok.success) {
        rec.shopError = (up && up.errors) ? JSON.stringify(up.errors).slice(0, 200) : "sin success";
      }
      shopCur = cur;
      out.shopCurrency = cur;
    }

    // 2) Carrito limpio: el mismo slug podría venir de una iteración previa.
    await gql("RemoveFromCart", { input: { sellableSlug: key }, currency: cur, context: CTX });

    // 3) AddToCart con la moneda del comprador.
    const add = await gql("AddToCart", {
      input: { sellableSlug: key, currency: cur, quantity: 1, extraInfo: EXTRA },
      currency: cur, context: CTX, abTests: [],
    });
    try {
      const c = add.data.addToCart.cart;
      rec.cartTotal = money(c.totalPrice);
      rec.cartDisplayable = money(c.displayablePrice);
      rec.cartUnits = money(c.unitsTotalPrice);
      rec.cartCashback = money(c.cashbackPrice);
      rec.countItems = c.countItems;
    } catch (e) { rec.addError = String(e); }
    dump();

    // 4) Selección de pasarela -> aquí aparece el precio REAL a cobrar.
    //    Se prueban las pasarelas preferidas en orden y se corta en cuanto una
    //    cotiza (cada llamada extra consume segundos del límite de 60 s).
    let quoted = false;
    for (const id of (PREF[cur] || []).slice(0, MAXP)) {
      if (await quote(rec, cur, id)) { quoted = true; break; }
    }

    // 5) Respaldo: si las pasarelas conocidas no cotizaron, se descubren las
    //    disponibles con GetAllPayments (query que falla de forma intermitente
    //    con PersistedQueryNotFound; por eso NO es el camino principal).
    if (!quoted) {
      const pays = await gql("GetAllPayments", { input: {} });
      const avail = (((pays || {}).data || {}).payments || [])
        .filter(p => p.available && p.type !== "WALLET")
        .map(p => ({ id: p.id, title: p.title || p.id }));
      out.methods[cur] = avail;
      for (const m of avail.slice(0, 3)) {
        if (await quote(rec, cur, m.id, m.title)) { quoted = true; break; }
      }
    }
    out.timing.push({ task: key + "/" + cur, ms: Date.now() - t0 });
  }
} catch (e) {
  out.fatal = String(e) + " | " + (e && e.stack ? e.stack.slice(0, 300) : "");
}
dump();
await sleep(800);
"""


# Página que abre el navegador de ScrapingAnt antes de ejecutar el snippet.
# El endpoint GraphQL es MUCHO más liviano que la PDP (30 s vs 55 s por request)
# y sirve igual: el snippet habla con la API desde el mismo origen. Si algún
# día esa URL deja de renderizar, el lote se reintenta contra la PDP.
SCRAPE_PAGE_URL = os.environ.get("ENEBA_SCRAPE_PAGE_URL") or GRAPHQL_ENDPOINT
# Página de respaldo (más pesada pero siempre renderizable).
SCRAPE_FALLBACK_URL = TARGET_URL

# Pasarelas preferidas por moneda. La primera disponible que liquida en la moneda
# del comprador es la que define el importe real cobrado (Payrails = tarjeta,
# ebanx_mercadopago_wallet = Mercado Pago Argentina, dlocal_pix = PIX).
PAYMENT_PREFERENCE: Dict[str, List[str]] = {
    "ARS": ["ebanx_mercadopago_wallet", "dlocal_boleto", "ebanx_picpay_wallet", "payrails_card"],
    "BRL": ["dlocal_pix", "dlocal_boleto", "ebanx_picpay_wallet", "payrails_card"],
    "EUR": ["payrails_card", "braintree_paypal", "payrails_apple_pay", "payrails_google_pay"],
    "USD": ["payrails_card", "braintree_paypal", "payrails_apple_pay", "payrails_google_pay"],
}


def build_checkout_snippet(
    assets: Dict[str, Any],
    tasks: List[Dict[str, str]],
) -> str:
    """Arma el JS que corre dentro del navegador de ScrapingAnt.

    `tasks` son pares (slug de paquete, moneda) a cotizar en la MISMA sesión.
    """
    hashes = {
        op: assets["hashes"][op]
        for op in (
            "AddToCart",
            "RemoveFromCart",
            "GetAllPayments",
            "SelectPaymentProvider",
            "UpdateCartShopCurrency",
        )
    }
    extra = []
    if ENEBA_USER_ID:
        extra.append({"name": "userId", "value": ENEBA_USER_ID})
    if ENEBA_ZONE_ID:
        extra.append({"name": "zoneId", "value": ENEBA_ZONE_ID})

    return (
        CHECKOUT_SNIPPET
        .replace("__HASHES__", json.dumps(hashes))
        .replace("__VERSION__", str(assets["version"]))
        .replace("__TASKS__", json.dumps(tasks))
        .replace("__PREF__", json.dumps(PAYMENT_PREFERENCE))
        .replace("__MAXP__", str(CHECKOUT_PROVIDER_ATTEMPTS))
        .replace("__EXTRA__", json.dumps(extra))
    )


class QuotaExhaustedError(RuntimeError):
    """ScrapingAnt rechazó el request por saldo agotado (HTTP 403 quota).

    No se resuelve reintentando ni esperando: hay que recargar créditos o
    cambiar de plan/clave. Por eso corta la corrida sin más reintentos.
    """


_requests_used = 0


def run_checkout_batch(
    assets: Dict[str, Any],
    tasks: List[Dict[str, str]],
    page_url: str = SCRAPE_PAGE_URL,
) -> Dict[str, Any]:
    """Ejecuta el checkout real de un lote (paquete, moneda) en UNA sesión de Brasil.

    Devuelve el diccionario que produjo el snippet (packs -> moneda -> datos).
    """
    global _requests_used
    if not SCRAPINGANT_API_KEY:
        raise RuntimeError("Falta SCRAPINGANT_API_KEY en .env para el modo scrapingant")
    if _requests_used >= SCRAPE_MAX_REQUESTS:
        raise QuotaExhaustedError(
            f"Techo de {SCRAPE_MAX_REQUESTS} requests por corrida alcanzado "
            f"(~{SCRAPE_MAX_REQUESTS * SCRAPINGANT_CREDIT_COST} créditos). Corta para no quemar el saldo."
        )

    snippet = build_checkout_snippet(assets, tasks)
    encoded = base64.b64encode(snippet.encode("utf-8")).decode()
    params = {
        "url": page_url,
        "x-api-key": SCRAPINGANT_API_KEY,
        "browser": "true",
        "proxy_type": SCRAPINGANT_PROXY_TYPE,
        "proxy_country": "BR",
        "timeout": str(SCRAPE_TIMEOUT),
        "js_snippet": encoded,
    }
    url = SCRAPINGANT_API_URL + "?" + urllib.parse.urlencode(params)

    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(request, timeout=SCRAPE_TIMEOUT * 3) as resp:
            html = resp.read().decode("utf-8", "ignore")
            status = resp.status
            credits = resp.headers.get("Ant-credits-cost")
    except urllib.error.HTTPError as exc:
        html = exc.read().decode("utf-8", "ignore")
        status = exc.code
        credits = exc.headers.get("Ant-credits-cost")

    _requests_used += 1
    if status != 200:
        if status == 403 and "quota" in html.lower():
            raise QuotaExhaustedError(f"ScrapingAnt sin saldo (HTTP 403): {html[:160]}")
        raise RuntimeError(f"ScrapingAnt HTTP {status}: {html[:160]}")
    log.info(f"    ScrapingAnt OK ({len(html)} bytes, {credits or '?'} créditos)")

    match = re.search(r"@@B64@@([A-Za-z0-9+/=]+)@@ENDB64@@", html)
    if not match:
        raise RuntimeError("ScrapingAnt no devolvió el bloque de diagnóstico (snippet incompleto)")
    return json.loads(base64.b64decode(match.group(1)).decode("utf-8"))


# ===========================================================================
#  MODO DIRECT: mismo flujo pero desde la IP local (0 créditos)
# ===========================================================================
def _direct_gql(session, assets: Dict[str, Any], op: str, variables: Dict[str, Any]) -> Dict[str, Any]:
    """Una llamada GraphQL con el mismo manejo de APQ transitorio que el snippet."""
    payload = {
        "operationName": op,
        "variables": variables,
        "extensions": {"persistedQuery": {"sha256Hash": assets["hashes"][op], "version": 1}},
    }
    headers = {
        "Accept": "application/json",
        "Content-Type": "application/json",
        "x-version": assets["version"],
        "Origin": "https://www.eneba.com",
        "Referer": TARGET_URL,
    }
    for attempt in range(1, 4):
        try:
            r = session.post(GRAPHQL_ENDPOINT, json=payload, headers=headers, timeout=HTTP_TIMEOUT)
            data = r.json()
            errs = " | ".join(e.get("message", "") for e in (data.get("errors") or []))
            if "PersistedQueryNotFound" in errs:
                time.sleep(0.5 * attempt)
                continue
            return data
        except Exception as e:
            if attempt == 3:
                return {"errors": [{"message": str(e)}]}
            time.sleep(0.5 * attempt)
    return {}


def run_checkout_batch_direct(
    assets: Dict[str, Any],
    tasks: List[Dict[str, str]],
) -> Dict[str, Any]:
    """Checkout real desde la IP local: sin proxy, sin navegador, sin créditos.

    Produce exactamente la misma estructura que el snippet de ScrapingAnt.
    """
    ctx = {"country": "BR", "language": "en", "region": "brazil"}
    extra = []
    if ENEBA_USER_ID:
        extra.append({"name": "userId", "value": ENEBA_USER_ID})
    if ENEBA_ZONE_ID:
        extra.append({"name": "zoneId", "value": ENEBA_ZONE_ID})

    session = curl_requests.Session(impersonate=IMPERSONATE)
    session.cookies.set("eneba_country", "BR", domain=".eneba.com")
    out: Dict[str, Any] = {"packs": {}, "methods": {}, "log": [], "geo": None, "mode": "direct"}

    try:
        g = _get_direct("https://ipinfo.io/json")
        info = json.loads(g)
        out["geo"] = {"ip": info.get("ip"), "country": info.get("country"),
                      "region": info.get("region"), "city": info.get("city")}
    except Exception as e:
        out["geo"] = {"error": str(e)}

    def money(m):
        if isinstance(m, dict) and m.get("amount") is not None:
            return {"amount": m["amount"], "currency": m.get("currency")}
        return None

    def quote(rec, cur, provider_id, title=""):
        sp = _direct_gql(session, assets, "SelectPaymentProvider", {
            "input": {"paymentType": "PAYMENT_GATEWAY", "paymentMethod": provider_id, "currency": cur},
        })
        cart = ((sp.get("data") or {}).get("selectPaymentProvider") or {}).get("cart") or {}
        if not cart:
            err = " | ".join(e.get("message", "") for e in (sp.get("errors") or []))
            rec["attempts"].append({"provider": provider_id, "error": err or "sin carrito"})
            return False
        item = (cart.get("items") or [{}])[0] or {}
        payable = money(cart.get("payablePrice"))
        displayable = money(cart.get("displayablePrice"))
        rec["attempts"].append({
            "provider": provider_id,
            "type": "",
            "title": title or provider_id,
            "payable": payable,
            "displayable": displayable,
            "total": money(cart.get("totalPrice")),
            "units": money(cart.get("unitsTotalPrice")),
            "base": money(item.get("unitPrice")),
            "cashback": money(cart.get("cashbackPrice")),
            "countItems": cart.get("countItems"),
        })
        return bool(
            (payable and payable.get("currency") == cur)
            or (displayable and displayable.get("currency") == cur)
        )

    shop_cur = None
    for task in tasks:
        cur = task["currency"]
        key = task["slug"]
        rec = out["packs"].setdefault(key, {})[cur] = {"attempts": []}

        if shop_cur != cur:
            up = _direct_gql(session, assets, "UpdateCartShopCurrency", {
                "input": {"currency": cur}, "context": ctx, "abTests": [],
            })
            ok = (up.get("data") or {}).get("updateCartShopCurrency") or {}
            if not ok.get("success"):
                rec["shopError"] = json.dumps(up.get("errors"), ensure_ascii=False)[:200]
            shop_cur = cur

        _direct_gql(session, assets, "RemoveFromCart", {
            "input": {"sellableSlug": key}, "currency": cur, "context": ctx,
        })
        add = _direct_gql(session, assets, "AddToCart", {
            "input": {"sellableSlug": key, "currency": cur, "quantity": 1, "extraInfo": extra},
            "currency": cur, "context": ctx, "abTests": [],
        })
        cart = ((add.get("data") or {}).get("addToCart") or {}).get("cart") or {}
        if cart:
            rec["cartTotal"] = money(cart.get("totalPrice"))
            rec["cartDisplayable"] = money(cart.get("displayablePrice"))
            rec["cartUnits"] = money(cart.get("unitsTotalPrice"))
            rec["cartCashback"] = money(cart.get("cashbackPrice"))
            rec["countItems"] = cart.get("countItems")
        else:
            rec["addError"] = json.dumps(add.get("errors"), ensure_ascii=False)[:200]

        quoted = False
        for provider_id in (PAYMENT_PREFERENCE.get(cur) or [])[:CHECKOUT_PROVIDER_ATTEMPTS]:
            if quote(rec, cur, provider_id):
                quoted = True
                break

        if not quoted:
            pays = _direct_gql(session, assets, "GetAllPayments", {"input": {}})
            avail = [p for p in ((pays.get("data") or {}).get("payments") or [])
                     if p.get("available") and p.get("type") != "WALLET"]
            out["methods"][cur] = [{"id": p.get("id"), "title": p.get("title")} for p in avail]
            for p in avail[:3]:
                if quote(rec, cur, p["id"], p.get("title") or p["id"]):
                    quoted = True
                    break

        if CHECKOUT_DELAY:
            time.sleep(CHECKOUT_DELAY)

    return out


def execute_checkout_batch(
    assets: Dict[str, Any],
    batch: List[Dict[str, str]],
    page_url: str = SCRAPE_PAGE_URL,
) -> Dict[str, Any]:
    """Punto único de entrada: elige el motor según SCRAPE_MODE."""
    if SCRAPE_MODE == "direct":
        return run_checkout_batch_direct(assets, batch)
    return run_checkout_batch(assets, batch, page_url)


def _fmt_cents(amount: float) -> str:
    return f"{float(amount) / 100:.2f}"


def get_credits_remaining() -> int | None:
    """Créditos que le quedan a la cuenta de ScrapingAnt (o None si no se puede saber)."""
    try:
        url = SCRAPINGANT_USAGE_URL + "?" + urllib.parse.urlencode({"x-api-key": SCRAPINGANT_API_KEY})
        with urllib.request.urlopen(url, timeout=20) as resp:
            data = json.loads(resp.read().decode("utf-8", "ignore"))
        remaining = data.get("remained_credits")
        if isinstance(remaining, (int, float)):
            return int(remaining)
    except Exception as e:
        log.warning(f"No se pudo consultar el saldo de ScrapingAnt: {e}")
    return None


def estimate_run_credits(tasks: int) -> int:
    """Créditos que consumirá la corrida (una request por lote)."""
    batches = (tasks + SCRAPE_BATCH_SIZE - 1) // SCRAPE_BATCH_SIZE
    return batches * SCRAPINGANT_CREDIT_COST


def select_checkout_price(rec: Dict[str, Any], currency: str) -> Tuple[str, str, str, str]:
    """Elige el precio realmente cobrado en `currency` y devuelve
    (precio, cashback, origen del dato, pasarela usada).

    Prioridad:
      1. `payablePrice` en la moneda pedida: es el importe que la pasarela cobra.
      2. `displayablePrice` en la moneda pedida: es el total que el checkout de
         Eneba MUESTRA al comprador cuando la pasarela liquida en otra moneda
         (p.ej. PIX liquida en BRL aunque el comprador pague en EUR).
    """
    attempts = [a for a in (rec.get("attempts") or []) if a.get("provider")]
    if not attempts:
        return "", "", "", ""

    chosen = None
    field = ""
    for a in attempts:
        p = a.get("payable") or {}
        if p.get("currency") == currency and p.get("amount") is not None:
            chosen, field = a, "payable"
            break
    if chosen is None:
        for a in attempts:
            d = a.get("displayable") or {}
            if d.get("currency") == currency and d.get("amount") is not None:
                chosen, field = a, "displayable"
                break
    if chosen is None:
        return "", "", "", ""

    amount = (chosen.get(field) or {}).get("amount")
    if amount is None:
        return "", "", "", ""

    # El cashback final viene en la moneda del carrito; si no, se usa el de
    # AddToCart (misma moneda del comprador).
    cashback = chosen.get("cashback") or {}
    if cashback.get("currency") != currency:
        cashback = rec.get("cartCashback") or {}
    cashback_amount = cashback.get("amount") if cashback.get("currency") == currency else None

    return (
        _fmt_cents(amount),
        (f"{float(cashback_amount) / 100:.2f}" if cashback_amount is not None else ""),
        field,
        str(chosen.get("provider") or ""),
    )


def simulate_checkout_scrapingant(
    assets: Dict[str, Any],
    auction: Dict[str, Any],
    currency: str,
) -> Dict[str, str]:
    """Checkout real de UN paquete y UNA moneda (una sesión, según SCRAPE_MODE)."""
    pack = {"slug": auction["slug"], "name": (auction.get("name") or "").strip()}
    task = {"slug": pack["slug"], "name": pack["name"], "currency": currency}
    data = execute_checkout_batch(assets, [task])
    rec = ((data.get("packs") or {}).get(pack["slug"]) or {}).get(currency) or {}
    price, cashback, source, provider = select_checkout_price(rec, currency)
    if not price:
        detail = "; ".join(str(a.get("error")) for a in (rec.get("attempts") or []) if a.get("error"))
        raise RuntimeError(f"Sin precio de checkout para {pack['name']} ({currency}) {detail}".strip())
    log.info(f"      precio via {provider} ({source})")
    return {"precio_checkout": price, "cashback_monto": cashback or "0.00"}


def main() -> int:
    engine = (
        f"SCRAPINGANT {SCRAPINGANT_PROXY_TYPE.upper()} BR"
        if SCRAPE_MODE != "direct"
        else "DIRECTO (IP local, 0 créditos)"
    )
    log.info("=" * 115)
    log.info(f" Eneba ML Diamonds Scraper -> PRECIOS REALES COBRADOS ({', '.join(CURRENCIES)}) | {engine}")
    log.info("=" * 115)

    try:
        assets = get_operation_assets()
        log.info(f"  OK Assets cargados | Build: {assets['version']}")
    except Exception as e:
        log.error(f"Error cargando assets de frontend: {e}")
        return 1

    data_by_currency: Dict[str, Dict[str, Dict[str, str]]] = {}
    nodes_by_currency: Dict[str, List[Dict[str, Any]]] = {}

    for cur in CURRENCIES:
        log.info(f"[FASE 1 - DIRECTO] Obteniendo catálogo en {cur}...")
        try:
            nodes = fetch_offers_direct(assets, cur)
            offers = parse_offers(nodes)
            data_by_currency[cur] = offers
            nodes_by_currency[cur] = nodes
            log.info(f"  OK {len(offers)} ofertas para {cur}")
        except Exception as e:
            log.error(f"  X Falló catálogo en {cur}: {e}")

    # Sin el catálogo completo no hay nada que cotizar: cortar rápido en vez de
    # gastar tiempo (y créditos) en cotizaciones que no se van a poder importar.
    missing_catalog = [cur for cur in CURRENCIES if not data_by_currency.get(cur)]
    if missing_catalog:
        log.error(
            f"El catálogo no devolvió ofertas en {missing_catalog}: se aborta la corrida. "
            "Reintentá en unos segundos."
        )
        return 1

    all_names: List[str] = []
    seen = set()
    for cur in CURRENCIES:
        for name in data_by_currency.get(cur, {}).keys():
            if name not in seen:
                seen.add(name)
                all_names.append(name)

    results: List[Dict[str, Any]] = []
    for name in all_names:
        row: Dict[str, Any] = {"Paquete": name}
        cb = ""
        for cur in CURRENCIES:
            info = data_by_currency.get(cur, {}).get(name, {})
            if not cb and info.get("Cashback_%"):
                cb = info["Cashback_%"]
            row[f"Precio_Catalogo_{cur}"] = info.get("Precio_Catalogo", "")
        row["Cashback_%"] = cb
        results.append(row)

    expected_quotes = 0
    if SIMULATE_CHECKOUT:
        if not (ENEBA_USER_ID and ENEBA_ZONE_ID):
            log.warning("[FASE 2] Omitida: Define ENEBA_USER_ID y ENEBA_ZONE_ID al inicio del script.")
        else:
            targets = results[:CHECKOUT_LIMIT] if CHECKOUT_LIMIT else results
            engine = (
                f"SCRAPINGANT {SCRAPINGANT_PROXY_TYPE.upper()} BR"
                if SCRAPE_MODE != "direct"
                else "DIRECTO (IP local, 0 créditos)"
            )
            log.info(
                f"[FASE 2 - {engine}] Cotizando {len(targets)} paquetes en {CURRENCIES}..."
            )

            # Slug por paquete (el AddToCart necesita el slug del sellable, no el del producto).
            slug_by_name: Dict[str, str] = {}
            for cur in CURRENCIES:
                for node in nodes_by_currency.get(cur, []):
                    name = (node.get("name") or "").strip()
                    slug = node.get("slug")
                    if name and slug:
                        slug_by_name.setdefault(name, slug)

            row_by_name = {item["Paquete"]: item for item in targets}

            # Una tarea = un (paquete, moneda). Todas las tareas de un lote se
            # cotizan en la MISMA sesión (una IP, un carrito, una moneda de tienda).
            # Se agrupan por moneda para no cambiar la moneda de tienda en cada
            # tarea (cada cambio es una llamada GraphQL extra).
            tasks: List[Dict[str, str]] = []
            for cur in CURRENCIES:
                for item in targets:
                    name = item["Paquete"]
                    if name not in slug_by_name:
                        continue
                    tasks.append({"slug": slug_by_name[name], "name": name, "currency": cur})

            queue = list(tasks)
            expected_quotes = len(tasks)
            round_no = 0

            # El plan free de ScrapingAnt da 10.000 créditos por mes y cada
            # request de navegador+residential cuesta 125: sin este control la
            # corrida diaria se queda sin saldo a mitad de mes.
            if SCRAPE_MODE != "direct":
                remaining = get_credits_remaining()
                estimated = estimate_run_credits(len(tasks))
                if remaining is not None:
                    log.info(f"  Saldo ScrapingAnt: {remaining} créditos (corrida estimada: ~{estimated})")
                    if remaining < estimated:
                        log.error(
                            f"Créditos insuficientes: quedan {remaining} y la corrida necesita ~{estimated}. "
                            "No se ejecuta el checkout (el snapshot anterior sigue vigente)."
                        )
                        return 1

            quota_exhausted = False
            while queue and round_no < CHECKOUT_MAX_ATTEMPTS and not quota_exhausted:
                round_no += 1
                # Antes de gastar en una ronda de reintentos, volver a mirar el
                # saldo: en el run del 27/11 los reintentos consumieron todo lo
                # que quedaba de la cuenta.
                if SCRAPE_MODE != "direct" and round_no > 1:
                    remaining = get_credits_remaining()
                    needed = estimate_run_credits(len(queue))
                    if remaining is not None and remaining < needed:
                        log.error(
                            f"Sin saldo para reintentar: quedan {remaining} créditos y harían falta ~{needed}. "
                            "Se corta la corrida."
                        )
                        break
                pending: List[Dict[str, str]] = []
                chunks = [queue[i:i + SCRAPE_BATCH_SIZE] for i in range(0, len(queue), SCRAPE_BATCH_SIZE)]

                for chunk_no, batch in enumerate(chunks, start=1):
                    log.info(
                        f"  Ronda {round_no}, lote {chunk_no}/{len(chunks)}: "
                        f"{len(batch)} cotizaciones -> 1 sesión"
                    )
                    data: Dict[str, Any] = {}
                    for attempt in range(1, CHECKOUT_MAX_ATTEMPTS + 1):
                        # El primer intento usa la página liviana; los reintentos
                        # alternan con la PDP como respaldo.
                        page = SCRAPE_PAGE_URL if attempt % 2 == 1 else SCRAPE_FALLBACK_URL
                        try:
                            data = execute_checkout_batch(assets, batch, page)
                            break
                        except QuotaExhaustedError as e:
                            log.error(f"    {e}")
                            quota_exhausted = True
                            break
                        except Exception as e:
                            log.warning(f"    Intento {attempt}/{CHECKOUT_MAX_ATTEMPTS} falló: {e}")
                            if attempt == CHECKOUT_MAX_ATTEMPTS:
                                log.error("    Lote descartado: sin datos de checkout")
                            else:
                                time.sleep(3 * attempt)
                    if quota_exhausted:
                        break

                    geo = data.get("geo") or {}
                    if geo.get("country"):
                        flag = "OK" if geo.get("country") == "BR" else "AVISO"
                        log.info(
                            f"    IP de la sesión: {geo.get('ip')} "
                            f"({geo.get('country')}/{geo.get('region')}) [{flag}]"
                        )
                    for msg in (data.get("log") or [])[:5]:
                        log.info(f"    snippet: {msg}")

                    for task in batch:
                        item = row_by_name.get(task["name"])
                        if not item:
                            continue
                        cur = task["currency"]
                        rec = ((data.get("packs") or {}).get(task["slug"]) or {}).get(cur) or {}
                        price, cashback, source, provider = select_checkout_price(rec, cur)
                        item[f"Precio_Checkout_{cur}"] = price
                        item[f"Cashback_Checkout_{cur}"] = cashback
                        item[f"Checkout_Origen_{cur}"] = source
                        item[f"Checkout_Metodo_{cur}"] = provider
                        cat = item.get(f"Precio_Catalogo_{cur}") or "-"
                        if price:
                            log.info(
                                f"  [OK] {task['name'][:22]:<22} ({cur}) -> Cat: {cat} | Chk: {price} "
                                f"({source} via {provider})"
                            )
                        else:
                            detail = "; ".join(
                                str(a.get("error")) for a in (rec.get("attempts") or []) if a.get("error")
                            )
                            log.warning(
                                f"  [X] {task['name'][:22]:<22} ({cur}): sin precio de checkout {detail}".strip()
                            )
                            pending.append(task)

                    if CHECKOUT_DELAY:
                        time.sleep(CHECKOUT_DELAY)

                if pending:
                    log.warning(
                        f"  {len(pending)} cotizaciones sin precio; se reintentan "
                        f"(ronda {round_no + 1}/{CHECKOUT_MAX_ATTEMPTS})"
                    )
                    time.sleep(3 * round_no)
                queue = pending

            if queue:
                log.error(
                    f"Quedan {len(queue)} cotizaciones sin precio de checkout tras "
                    f"{CHECKOUT_MAX_ATTEMPTS} rondas: no se importarán como válidas."
                )

    measured = sum(
        1 for r in results
        for cur in CURRENCIES
        if str(r.get(f"Precio_Checkout_{cur}") or "").strip()
    )
    expected = expected_quotes or (len(results) * len(CURRENCIES))
    if SIMULATE_CHECKOUT and measured < expected:
        log.error(
            f"Solo {measured}/{expected} cotizaciones de checkout se resolvieron: "
            "no se importa un snapshot incompleto (el importador lo rechazaría)."
        )
        return 1

    output = {
        "metadata": {
            "game": "mlbb",
            "target": TARGET_URL,
            "provider": "ScrapingAnt",
            "proxy_type": SCRAPINGANT_PROXY_TYPE,
            "checkout_region": "BR",
            "currencies": CURRENCIES,
            "timestamp_utc": datetime.now(timezone.utc).isoformat(),
            "total_packages": len(results),
            "checkout_method": "SelectPaymentProvider.payablePrice (fallback displayablePrice)",
        },
        "results": results,
    }
    Path(OUTPUT_FILE).parent.mkdir(parents=True, exist_ok=True)
    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)

    # -------------------------------------------------------------------
    # TABLA COMPARATIVA: PRECIOS REALES COBRADOS (SIN DESCONTAR CASHBACK)
    # -------------------------------------------------------------------
    log.info("\n" + "=" * 110)
    header = (
        f"{'Paquete':<28} | "
        f"{'AR$ Cat':>7} | {'AR$ Chk':>7} | "
        f"{'$ Cat':>6} | {'$ Chk':>6} | "
        f"{'€ Cat':>6} | {'€ Chk':>6} | "
        f"{'CB %':>5}"
    )
    log.info(header)
    log.info("-" * 110)

    for r in results:
        p_ars_cat = r.get("Precio_Catalogo_ARS") or "-"
        p_ars_chk = r.get("Precio_Checkout_ARS") or "-"
        p_usd_cat = r.get("Precio_Catalogo_USD") or "-"
        p_usd_chk = r.get("Precio_Checkout_USD") or "-"
        p_eur_cat = r.get("Precio_Catalogo_EUR") or "-"
        p_eur_chk = r.get("Precio_Checkout_EUR") or "-"
        cb = (r.get("Cashback_%") or "0") + "%"

        line = (
            f"{r['Paquete'][:28]:<28} | "
            f"{p_ars_cat:>7} | {p_ars_chk:>7} | "
            f"{p_usd_cat:>6} | {p_usd_chk:>6} | "
            f"{p_eur_cat:>6} | {p_eur_chk:>6} | "
            f"{cb:>5}"
        )
        log.info(line)

    log.info("=" * 110)
    log.info(f"Proceso completado. Guardado en {OUTPUT_FILE}")
    remaining = get_credits_remaining()
    if remaining is not None:
        log.info(f"Saldo ScrapingAnt tras la corrida: {remaining} créditos")
    return 0


if __name__ == "__main__":
    sys.exit(main())