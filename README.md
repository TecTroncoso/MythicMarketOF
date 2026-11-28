<div align="center">

<img src="public/logo.webp" alt="Mythic Market" width="88" />

# ⚔️ Mythic Market

**Tienda de recargas para gamers — rápida, segura y sin fricción.**

Top-up de *Mobile Legends* con verificación de jugador en tiempo real, precios vivos del proveedor con markup por item, y una arquitectura **Zero-Trust** de punta a punta.

[![Next.js 15](https://img.shields.io/badge/Next.js%2015-000000?style=for-the-badge&logo=next.js&logoColor=white)](https://nextjs.org/)
[![React 19](https://img.shields.io/badge/React%2019-20232A?style=for-the-badge&logo=react&logoColor=61DAFB)](https://react.dev/)
[![TypeScript 5.9](https://img.shields.io/badge/TypeScript%205.9-3178C6?style=for-the-badge&logo=typescript&logoColor=white)](https://www.typescriptlang.org/)
[![Tailwind v4](https://img.shields.io/badge/Tailwind%20v4-06B6D4?style=for-the-badge&logo=tailwindcss&logoColor=white)](https://tailwindcss.com/)

[![Tests 347](https://img.shields.io/badge/tests-347%20passing-success?style=for-the-badge&logo=vitest&logoColor=white)](#-testing)
[![Turso](https://img.shields.io/badge/Turso-LibSQL-4EBBB7?style=for-the-badge&logo=turso&logoColor=white)](https://turso.tech/)
[![Drizzle](https://img.shields.io/badge/Drizzle-ORM-C5F74F?style=for-the-badge&logo=drizzle&logoColor=black)](https://orm.drizzle.team/)
[![NextAuth v5](https://img.shields.io/badge/NextAuth-v5-7B16D0?style=for-the-badge)](https://authjs.dev/)

</div>

---

## 🚀 Puesta en marcha

```bash
git clone https://github.com/TecTroncoso/MythicMarketOF.git
cd MythicMarket
npm install
cp .env.example .env   # completa las credenciales (ver tabla)
npm run db:push        # crea el schema en Turso
npm run dev            # → http://localhost:3000
```

Para probar el panel admin: `npm run set-admin -- tu@email.com` → [http://localhost:3000/admin](http://localhost:3000/admin).

## 📖 Contenido

| | | |
|---|---|---|
| [Sobre el proyecto](#-sobre-el-proyecto) | [Motor de precios](#-motor-de-precios-live) | [Verificación MLBB](#-verificación-de-jugador-mlbb) |
| [Características](#-características) | [Checkout regional](#-checkout-regional-y-pagos) | [Panel admin & scraper](#-panel-de-administración) |
| [Stack](#-stack-tecnológico) | [Seguridad Zero-Trust](#-seguridad-zero-trust) | [Estructura](#-estructura-del-proyecto) |
| [Variables de entorno](#-variables-de-entorno) | [Testing](#-testing) | [Scripts](#-scripts-disponibles) |

## 🎮 Sobre el proyecto

Venta de diamantes y pases de *Mobile Legends* con márgenes controlados al centavo: el comprador elige paquete, **verifica la cuenta destino en tiempo real**, paga con el método de su región y recibe instrucciones + factura PDF. El operador administra todo desde un panel con RBAC: órdenes, precios del proveedor, márgenes por item y combos promocionales.

Sin DOM lento ni JS pesado de más: **Server Components por defecto**, cliente solo donde hay interacción real.

## ✨ Características

| Área | Detalle |
|---|---|
| 🛒 **Catálogo vivo** | El grid "Select Top-Up" se alimenta del **último snapshot del proveedor** (Eneba) con markups por item; sin snapshot cae al catálogo estático sin romperse. El cliente jamás envía precios. |
| 🏷️ **Markup por item** | Cada paquete y cada combo define su USD (LATAM), EUR (Europa) y ARS (Argentina) en `/admin/precios/mlbb`. Sin markup → vende a costo y el panel lo marca "SIN MARKUP". |
| 🧩 **Combos** | El admin combina paquetes con cantidades (ej. `3x Weekly Diamond Pass`); el coste se resuelve en vivo contra el último snapshot. |
| 🌎 **Checkout regional** | País detectado vía headers del edge → región **EU (€)**, **LATAM (US$)** o **Argentina (AR$)**; la moneda la decide el servidor, nunca el cliente. Un comprador argentino ve los precios en pesos desde el primer render. |
| 💳 **9 métodos de pago** | PayPal · Tarjeta · SEPA · Bizum · N26 · Revolut (EU) · Mercado Pago · Pix · Binance USDT (LATAM/AR), con validación regex por método en cliente y servidor. |
| 🔍 **Verificación MLBB en vivo** | Nickname y país antes de pagar; 3 upstreams en paralelo con `Promise.any`, timeout 12 s y caché 24 h / 5 min. |
| 🤖 **Anti-bot** | Cloudflare Turnstile verificado server-side en registro, login y pedido de magic link. |
| 🔐 **Login sin contraseña** | Magic link por email vía Resend (enlace de 10 min, un solo uso, rate limit por email **y** por IP). Google OAuth queda opcional: si no hay credenciales o el cliente está deshabilitado, el botón ni se muestra. |
| 🚦 **Rate limiting** | Ventanas deslizantes por IP/usuario (Upstash Redis si se configura; sin ese servicio el límite es por instancia en memoria — ver nota de seguridad). |
| 🗄️ **Índices en Turso** | Índices reales en las tablas calientes (`orders` userId/createdAt/status/productId/MLBB · `supplier_price_rows` snapshot+position · `supplier_price_snapshots` game+scrapedAt · `store_combos` game); nada de full-scan en el storefront. |
| ⚡ **Caché del catálogo** | `getStoreProducts` se sirve desde la **Next.js Data Cache** (gratis en Vercel, 60 s, tag `catalog:<game>`) en vez de 4 llamadas HTTPS a Turso por request; las acciones admin la purgan con `revalidateTag`. |
| 🧾 **Facturas PDF** | A4 con la identidad de marca, generadas on-demand por orden y servidas con `private, max-age=300` (los reprints no vuelven a renderizar el PDF). |
| 🔎 **Búsqueda en vivo** | El navbar busca **paquetes** del catálogo y lleva a `/topup/mlbb?product=<id>` con el paquete ya preseleccionado; en el home busca **juegos** y lleva a su top-up. Debounce 300 ms + rate limit por IP. |
| 🖼️ **Assets livianos** | `public/` pesa **1,72 MB** (antes 13,9 MB): imágenes en WebP y redimensionadas al tamaño real de uso, con `Cache-Control` en las rutas públicas. |
| 📋 **Historial paginado** | El dashboard del comprador trae 20 órdenes por página, apoyándose en el índice `(userId, createdAt)`. |
| 💬 **Soporte geo-horario** | Widget WhatsApp que enruta al agente correcto (AR/ES) según país y turno IANA. |
| 🛡️ **RBAC triple capa** | Edge Middleware → página server-side → cada Server Action/API repite el check de rol. |

## 🛠 Stack tecnológico

| Capa | Tecnología |
|---|---|
| Framework | Next.js 15 · App Router · React 19 · Server Components por defecto |
| Lenguaje | TypeScript 5.9 `strict` |
| Datos | Turso (LibSQL) · Drizzle ORM · migraciones versionadas en `drizzle/` |
| Auth | NextAuth v5 · magic link por email (Resend) + credenciales (bcrypt) · Google OAuth opcional · JWT con rol |
| Infra edge | Next.js Data Cache (catálogo, gratis en Vercel) · Cloudflare Turnstile · Upstash Redis *opcional* (rate limit compartido) |
| Validación | Zod v4 en cada frontera |
| Estilos | Tailwind CSS v4 · contraste WCAG AAA |
| PDF | @react-pdf/renderer |
| Testing | Vitest · Testing Library · happy-dom |
| Scraper | Python 3.13 · curl_cffi · ScrapingAnt (GitHub Actions en producción) |

## 💰 Motor de precios live

El corazón del negocio. Tres fuentes componen el catálogo que ve el comprador:

```
scrapers/eneba_mlbb.py ──► supplier_price_snapshots ─┐
   (Eneba: Cat/Chk en ARS/USD/EUR)                   ├─► lib/store-catalog.ts ──► /topup/mlbb
store_combos (admin: sumas con cantidades) ──────────┤        ▲
item_markups (admin: % USD, EUR y ARS por item) ─────┘   precio autoritativo
                                                  en el servidor (checkout)
```

| Regla | Detalle |
|---|---|
| Paquete del proveedor | `venta = checkoutProveedor × (1 + markupDelItem)` por moneda (USD · EUR · ARS). |
| Combo | `venta = Σ(checkout × cantidad) × (1 + markupDelCombo)` — los markups de los componentes **no** se heredan. |
| Item sin markup | Vende **a costo** (0%) y el panel lo marca en rojo "SIN MARKUP". |
| Moneda faltante | Un paquete sin checkout EUR/ARS no se muestra a compradores EU/AR (en vez de cobrar con la moneda equivocada). |
| Snapshot nuevo | Los precios se revalúan solos: costos y combos siguen el último scrape. |

Dashboard: [localhost:3000/dashboard](http://localhost:3000/dashboard) muestra al comprador sus órdenes `pending` con factura descargable.

## 💳 Checkout regional y pagos

| Región | Moneda | Métodos |
|---|---|---|
| 🇪🇺 Europa | EUR € | PayPal · Tarjeta · SEPA · Bizum · N26 · Revolut |
| 🌎 LATAM | USD $ | Mercado Pago · PayPal · Pix · Binance USDT |
| 🇦🇷 Argentina | ARS $ | Mercado Pago · Tarjeta · PayPal · Binance USDT (sin Pix) |

Región auto-detectada (`x-vercel-ip-country` / `cf-ipcountry`), sobrescribible en el modal. Cada método exige su campo (email, IBAN, teléfono, clave Pix…) con regex validada en ambos lados. Al confirmar, la orden queda `pending` con instrucciones de pago + comprobante WhatsApp pre-armado (`wa.me`) + factura PDF.

### 🇦🇷 Argentina en pesos (ARS)

- **Detección por IP**: `countryToRegion("AR")` devuelve la región `ar` **antes** de evaluar LATAM, así que un cliente argentino nunca cae en USD. La IP se lee de los headers del edge (`x-vercel-ip-country` en Vercel, `cf-ipcountry` en Cloudflare); si no hay header, la región por defecto sigue siendo LATAM.
- **Precios en ARS de punta a punta**: el grid, el resumen y el checkout usan `priceArsCents` del snapshot del proveedor (`checkoutArsCents × (1 + markupArs)`). El contexto del servidor devuelve el precio de **las tres regiones** por producto, así que cambiar de región en el modal re-precia al instante, sin refetch y sin refetch de la página.
- **Fallback**: sin snapshot (o sin precio ARS) se usa el catálogo estático con una tasa fija simulada (`USD_ARS_RATE = 1550`); con snapshot, manda el precio real del scraper.
- **Formato local**: los importes se muestran con `Intl.NumberFormat("es-AR")` (`$ 4.634,50`), en el grid, el resumen, la factura PDF y el comprobante de WhatsApp.
- **Stats del admin**: "Monto total" suma órdenes de EUR/ARS/USD mezcladas, por eso el agregado normaliza cada importe a USD (tasa EUR→USD y USD→ARS fijas) antes de sumar.

> [!NOTE]
> El cobro real está pendiente de integración (Stripe / PayPal API / Mercado Pago). Los puntos de extensión están marcados en `lib/actions/checkout.ts`.

## 🔐 Seguridad Zero-Trust

Nada que llegue del cliente es confiable; cada frontera valida en el servidor:

```
Cliente ──► Edge Middleware (RBAC) ──► Server Action / Route Handler
                                          ├─ 1. Sesión obligatoria (auth())
                                          ├─ 2. Zod estricto en el payload
                                          ├─ 3. Reglas de negocio (región ↔ método)
                                          ├─ 4. Precio resuelto EN EL SERVIDOR
                                          └─ 5. Rate limit por IP/usuario
                                                ▼
                                            Turso (LibSQL)
```

- **RBAC en 3 capas**: middleware bloquea `/admin`, la página repite el check de rol, y cada action/API lo verifica otra vez.
- **Precio autoritativo**: el grid muestra precios calculados en servidor; la orden persiste los centavos resueltos allí mismo.
- **IP de cliente** para rate limiting via `x-real-ip` / `x-forwarded-for` del proxy de confianza.

## 🔍 Verificación de jugador MLBB

```
CheckoutSection (debounce 300 ms)
   ↓ POST /api/mlbb/lookup       (rate limit 30/min por IP · Zod)
lib/mlbb/client.ts (Promise.any, 12 s por upstream)
   ├─ 1. bananagameshop.com/api/mlbb/validasi   (GET)
   ├─ 2. gopay.co.id/games/v1/order/user-account (POST)
   └─ 3. api.isan.eu.org/nickname/ml            (GET)
Caché: 24 h positiva / 5 min negativa (sentinela anti-martilleo)
```

Si los tres fallan → fallo suave `LOOKUP_FAILED` y la compra sigue habilitada. Cambiar de proveedor exige tocar **un solo archivo**.

## 🛡️ Panel de administración

Ruta protegida en tres niveles (`role = "admin"`):

- `/admin` — órdenes con stats agregadas (normalizadas a USD para mezclar monedas), filtros sanitizados, cambio de estado (`pending` → `paid`/`cancelled`).
- `/admin/precios` — catálogo de juegos con fecha del último scrape.
- `/admin/precios/mlbb` — tabla Cat/Chk ARS/USD/EUR del proveedor, columna **Venta**, editor de **markup por item**, gestión de **combos** y botón **"Actualizar precios"**.

Para promover un admin: `npm run set-admin -- usuario@email.com`.

## 🕷️ Scraper de precios

El botón del panel dispara el mismo scraper con dos motores según el entorno:

| Entorno | Mecanismo |
|---|---|
| Local | `spawn` directo de `venv/Scripts/python.exe` (auto-detectado; `ENEBA_PYTHON_PATH` como override). |
| Vercel | Dispatch de `.github/workflows/scrape-prices.yml` (GitHub Actions) + lectura de estado por API. |

**Se actualiza solo**: el workflow corre a las **06:00 UTC** (`schedule: cron`), sin tocar el botón ni nada. El disparo manual desde el panel sigue funcionando igual.

> **Costo de créditos**: cada corrida usa ~625 créditos de ScrapingAnt (5 requests de navegador con proxy residential, 125 c/u). El plan free da 10.000 créditos/mes, así que el cron va **cada 2 días** (~9.375/mes). El scraper consulta el saldo antes de empezar y se corta solo si no alcanza (el snapshot anterior sigue vigente). Con el plan de $19 (100.000 créditos) se puede volver a diario.

Cada corrida crea un snapshot inmutable (`supplier_price_snapshots` + `supplier_price_rows`, precios en centavos); el historial sirve para auditar márgenes. Consola alternativa: `python scrapers/eneba_mlbb.py` → `npm run import-eneba`.

### Qué se considera "precio de checkout"

El scraper publica **dos precios por moneda** y no son intercambiables:

| Campo | Qué es | De dónde sale |
|---|---|---|
| `Precio_Catalogo_<CUR>` | El precio que muestra la PDP de Eneba (catálogo). | `ProductNoCache` (GraphQL, directo). Es igual desde cualquier IP. |
| `Precio_Checkout_<CUR>` | **El importe real que cobra Eneba** en el checkout. | `SelectPaymentProvider.payablePrice` (o `displayablePrice` si la pasarela liquida en otra moneda). |

Medido contra la web renderizada (VPN Brasil) para el pack "78 Diamonds + 8 Bonus":

| Momento | Lo que muestra la web |
|---|---|
| PDP (catálogo) | R$ 7,48 |
| Carrito (Sub-total) | R$ 7,48 |
| **Checkout (Total)** | **R$ 10,10** ← lo que se cobra |

El scraper anterior publicaba el precio del carrito (R$ 7,48) y por eso el storefront mostraba un precio distinto al que termina cobrando Eneba. Ahora `Precio_Checkout_*` es el `payablePrice` de la pasarela (R$ 10,10), que es exactamente lo que el frontend de Eneba envía a la gateway.

Detalles que sostienen la medición:

- **Proxy `residential` + `proxy_country=BR`**: el pool `datacenter` "BR" de ScrapingAnt devuelve IPs que Eneba geolocaliza en **Nueva York** (checkout y precios de EE.UU.). Con `residential` la IP sí es de Brasil.
- **Una sesión = un request**: el carrito de Eneba vive atado a cookies **e IP**. Todo el flujo (`UpdateCartShopCurrency` → `RemoveFromCart` → `AddToCart` → `SelectPaymentProvider`) corre dentro de **un** request de ScrapingAnt con `js_snippet` (125 créditos). Entre requests el proxy rota de IP y el carrito se pierde.
- **`GetAllPayments` no se usa en el camino principal**: esa query falla de forma intermitente con `PersistedQueryNotFound` (el registro APQ de Eneba es inconsistente entre edges del CDN) y dejaba el ~70 % de las cotizaciones vacías. Se cotiza llamando directo a `SelectPaymentProvider` con las pasarelas preferidas por moneda, y `GetAllPayments` queda solo como respaldo.
- **Moneda de tienda explícita**: sin `UpdateCartShopCurrency` Eneba mezcla precios regionales y el resultado no es reproducible.
- El importador **descarta** las filas que no tienen precio de checkout en todas las monedas: publicar el precio de catálogo como si fuera el real es justamente el bug que se corrigió.

### Errores típicos del scraper

| Error en el log | Qué significa | Qué hacer |
|---|---|---|
| `ScrapingAnt HTTP 403: Requests quota limit reached` | **Saldo agotado** del plan (no es rate limit: esperar no lo arregla). | Recargar créditos / cambiar de plan o de clave. El plan free se renueva cada mes. El scraper lo detecta y corta sin seguir reintentando. |
| `SSL: CERTIFICATE_VERIFY_FAILED: certificate has expired` | El almacén de CA **del sistema** está vencido (pasa en el runner de Ubuntu de GitHub Actions). | Ya está resuelto: el scraper usa el bundle de CA de `certifi` (pinneado en `scrapers/requirements.txt`) en vez del del SO, y aborta la corrida al primer error de red en vez de reintentarlo 36 veces. |
| `GetAllPayments fallo persistente` | APQ de Eneba inestable (`PersistedQueryNotFound`). | Ya no afecta: la cotización no depende de esa query desde el fix. |
| `No se pudo extraer el bundle activo de Eneba` | La PDP no descargó (52x de Cloudflare o cambio de estructura). | Reintentar. **No** se usan bundles viejos: sus hashes APQ ya no sirven y la corrida saldría vacía. |
| `Solo N/M cotizaciones de checkout se resolvieron` | La corrida quedó incompleta. | No se importa nada: el snapshot anterior sigue vigente. |

<details>
<summary><b>Añadir un juego nuevo</b></summary>

1. Crear `scrapers/eneba_<juego>.py` que escriba `scrapers/output/` con `"game": "<id>"`.
2. Registrar el juego en `lib/supplier-games.ts` y el script en `lib/scrapers.ts`.
3. Registrar el caso en el workflow (`if: inputs.game == '<id>'` + opción en `options`).
4. Dependencias Python en `scrapers/requirements.txt` (versionadas).

</details>

## 📁 Estructura del proyecto

```
app/
├── api/
│   ├── admin/scrape-prices/    # POST dispara scraper · GET estado (local | GitHub Actions)
│   ├── auth/[...nextauth]/     # Handlers NextAuth
│   ├── mlbb/lookup/            # POST lookup con rate limit + cache + fallback
│   ├── orders/[id]/invoice/    # Factura PDF on-demand
│   └── support/on-duty/        # Agente activo según geo/horario
├── admin/                      # Panel RBAC · precios/[game] con tablas y markups
├── dashboard/                  # Órdenes del usuario + facturas
├── login/, register/           # Auth (Server Components)
└── topup/mlbb/                 # Flujo de compra

components/
├── admin/                      # AdminOrdersPanel · AdminSidebar · ScrapePricesButton · StoreCombosPanel · ItemMarkupEditor · PricesGameShell
├── home/                       # Hero · categorías · best-sellers · HomeSearchBar (búsqueda de juegos)
├── CheckoutSection.tsx         # Checkout client-side (lazy)
├── NavbarSearch.tsx            # Búsqueda de paquetes en el navbar
├── PaymentModal.tsx            # Instrucciones + comprobante WhatsApp
└── WhatsAppWidget.tsx          # Soporte geo-horario

lib/
├── actions/                    # Server Actions: auth · checkout · admin · search · combos · item-markups
├── store-catalog.ts            # Catálogo live (Data Cache 60s): snapshot + combos + markups → productos (USD/EUR/ARS)
├── item-markups.ts             # Markup por item (tabla item_markups; 0% si falta)
├── store-combos.ts             # Combos del admin (tabla store_combos)
├── markup.ts                   # Primitivas de markup PURAS (seguro en cliente)
├── catalog.ts                  # Catálogo estático de respaldo
├── payments.ts                 # Regiones (EU/LATAM/AR), métodos, validaciones, conversión
├── mlbb/client.ts              # Único punto que conoce los 3 upstreams
├── supplier-games.ts           # Registro de juegos con tracking
├── scrapers.ts / scrape-jobs.ts# Registro y runner del scraper (local · GitHub Actions)
├── supplier-prices.ts          # Parser JSON → snapshot + consultas del panel
├── cache.ts / rate-limit.ts    # Upstash ↔ in-memory auto-seleccionados
├── validations/                # Schemas Zod de todas las fronteras
├── db/                         # Schema Drizzle + cliente LibSQL
├── invoice-pdf.tsx             # Plantilla factura A4
└── support-schedule.ts         # Turnos AR/ES por zona horaria

scrapers/                       # Python + output/ (JSON del último scrape, ignorado por git)
scripts/                        # set-admin.ts · import-eneba-prices.ts
.github/workflows/              # scrape-prices.yml
drizzle/                        # Migraciones SQL versionadas (0000–0012)
```

## 🔑 Variables de entorno

| Variable | Requerida | Propósito |
|---|---|---|
| `AUTH_SECRET` | ✅ | Firma de sesiones (`npx auth secret` genera una). |
| `RESEND_API_KEY` | ✅ | Magic link por email. Sin esta variable el provider Email no se registra (el login por contraseña sigue funcionando). |
| `RESEND_FROM_EMAIL` | Recomendada | Remitente del magic link. Para probar: `MythicMarket <onboarding@resend.dev>` (solo entrega al email de la cuenta Resend). En producción, un dominio verificado en Resend. |
| `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET` | Opcional | OAuth de Google. Sin ambas, el provider no se registra. |
| `NEXT_PUBLIC_GOOGLE_ENABLED` | Opcional | `"true"` muestra el botón de Google en login/registro (requiere un cliente OAuth habilitado). Se inlinea en build: cambiarla exige redeploy. |
| `AUTH_URL` / `AUTH_TRUST_HOST` | Opcional | En Vercel Auth.js detecta el host solo. Fijar `AUTH_URL` si querés que los enlaces del magic link apunten siempre al dominio final. |
| `TURSO_DATABASE_URL` / `TURSO_AUTH_TOKEN` | ✅ | Base de datos. |
| `NEXT_PUBLIC_TURNSTILE_SITE_KEY` / `TURNSTILE_SECRET_KEY` | ✅ | Anti-bot (`.env.example` trae claves de prueba). |
| `UPSTASH_REDIS_REST_URL` / `UPSTASH_REDIS_REST_TOKEN` | Opcional | Rate limit compartido. **Sin este servicio el límite queda por instancia en memoria**, y en Vercel eso no comparte estado entre lambdas. El catálogo **no** depende de él: usa la Next.js Data Cache. |
| `SCRAPINGANT_API_KEY` | Scraper | Proxy **residential** de Brasil para consultar el checkout real. |
| `ENEBA_USER_ID` / `ENEBA_ZONE_ID` | Scraper | Cuenta MLBB de simulación de checkout. |
| `ENEBA_PYTHON_PATH` | Opcional | Ruta al Python del venv si no se detecta solo. |
| `ENEBA_SCRAPE_PAGE_URL` | Opcional | Página que abre el navegador antes del `js_snippet`. Por defecto el endpoint GraphQL (más liviano que la PDP). |
| `ENEBA_SCRAPE_MAX_REQUESTS` | Opcional | Techo de requests de ScrapingAnt por corrida (default 10 ≈ 1.250 créditos). Evita quemar el saldo con reintentos. |
| `ENEBA_CURRENCIES` / `ENEBA_CHECKOUT_LIMIT` | Opcional | Subconjunto de monedas (`ARS,USD`) o de paquetes para corridas parciales de diagnóstico. |
| `GITHUB_REPO` / `GITHUB_TOKEN` | Solo Vercel | Disparo del workflow por API (PAT con `actions:write`). |

> [!IMPORTANT]
> Los 5 valores del scraper/Turso deben existir como **secrets de GitHub Actions** para el modo Vercel: `SCRAPINGANT_API_KEY`, `ENEBA_USER_ID`, `ENEBA_ZONE_ID`, `TURSO_DATABASE_URL`, `TURSO_AUTH_TOKEN`. Si falta alguno, el workflow lo reporta en su primer paso.

## 🧪 Testing

**347 tests · 31 archivos · todos en verde.**

| Capa | Cubierto |
|---|---|
| Lógica pura | Pagos (regiones EU/LATAM/AR, conversión ARS), catálogo, store-catalog (combo/markup/overrides ARS), parser del scraper, horarios, order-number, caché, rate-limit, IP, errores de Auth.js y plantilla del magic link |
| Server Actions | auth · checkout (contexto por región + orden ARS) · admin · search · combos · item-markups |
| Route handlers | `/api/mlbb/lookup` · `/api/orders/[id]/invoice` |
| Componentes | `CheckoutSection` (incluye cambio de región a Argentina) · `WhatsAppWidget` (happy-dom opt-in) |

```bash
npm run test            # watch
npm run test:run        # suite completa
npm run test:coverage   # cobertura v8 sobre lib/**
```

Convenciones: tests colocalizados (`foo.ts` → `foo.test.ts`), entorno global `node`, mocks acotados por test.

> [!TIP]
> En Windows, antepón `NODE_OPTIONS="--max-semi-space-size=512 --max-old-space-size=4096"` a `tsc --noEmit` y `eslint .` para evitar OOM de NewSpace con `eslint-config-next@16`.

## 📜 Scripts disponibles

| Script | Qué hace |
|---|---|
| `npm run dev` / `build` / `start` | Ciclo de desarrollo habitual. |
| `npm run lint` | ESLint flat config. |
| `npm run db:generate` / `db:push` | Migraciones Drizzle → Turso. |
| `npm run set-admin -- <email>` | Promueve a admin (idempotente). |
| `npm run import-eneba` | Importa el JSON del scraper como snapshot. |
| `npm run test` / `test:run` / `test:coverage` | Suite Vitest. |
| `npm run clean` | Borra artefactos de build. |

## 🏗️ Notas de arquitectura

- **Degradación elegante por diseño**: cada dependencia externa (Upstash, Turnstile, los tres upstreams MLBB, el snapshot) tiene un modo de fallo documentado que mantiene el flujo del usuario funcionando.
- **Módulos puros compartidos**: `markup.ts`, `catalog.ts` y `payments.ts` no importan nada de servidor — seguros en ambos bundles y testeables sin mocks. Los paneles del admin (componentes cliente) nunca importan directamente módulos DB, para no arrastrar libsql al navegador.
- **Swap de upstreams en un archivo**: `lib/mlbb/client.ts` concentra los 3 endpoints de lookup; migrar a API paga es un cambio acotado con sus tests.
- **La sesión se resuelve una vez, en el servidor**: las páginas que ya necesitan `auth()` (JWT, sin consulta a Turso) le pasan la sesión al navbar y al checkout. Los componentes mantienen el `fetch` a `/api/auth/session` como *fallback* para páginas que no la pasan, nunca como camino normal.
- **El fondo global es una capa fija propia** (`z-index: -20` en `layout.tsx`), no un `background-attachment: fixed` sobre `<body>`: mismo resultado visual sin el repaint de viewport completo en cada frame de scroll en Safari móvil. El orden de apilado (fondo → overlay → scanlines → contenido) está fijado por los `z-index` de `globals.css`.
- **Solo se precarga lo que compite por el LCP**: el héroe del checkout y el del home llevan `priority`; el resto de imágenes (logo del navbar, logo del juego) se cargan por debajo del pliegue con `sizes` explícito.

## 📄 Licencia

Proyecto privado. Todos los derechos reservados.

---

<div align="center">
<sub>Construido para sobrevivir a una web hostil. ⚔️</sub>
</div>
