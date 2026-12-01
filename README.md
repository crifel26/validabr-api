# ValidaBR API

Micro-SaaS API REST **100% determinística** (zero scraping externo, latência sub-5 ms) para validação fiscal/comercial brasileira, higienização em lote, geração oficial de **Pix Copia e Cola estático (BACEN EMV QR Code + CRC16-CCITT `0xFFFF`)** e cálculo/validação **GTIN/EAN-13 e EAN-8**.

Inclui controle de assinaturas por chave (`X-API-Key`), contagem atômica diária em SQLite, CLI administrativa para emissão de chaves de clientes pagantes, landing page comercial estática com testador client-side (`landing/index.html`) e suporte nativo a **Render** e **RapidAPI**.

---

## Modelo de Monetização e Planos

| Plano | Preço Mensal | Cota Diária | Capacidade Estimada/Mês | Público-Alvo |
| :--- | :--- | :--- | :--- | :--- |
| **Free** | R$ 0/mês | 100 req/dia | ~3.000 req/mês | Testes, PoCs e homologação |
| **Pro** | **R$ 39/mês** | 5.000 req/dia | ~150.000 req/mês | Lojas virtuais, ERPs PME e SaaS B2B |
| **Business** | **R$ 119/mês** | 50.000 req/dia | ~1.500.000 req/mês | Gateways, fintechs, integradores e alto volume |

> **Observação comercial:** Cada chamada a `/v1/validar/lote` processa até **500 documentos mistos** consumindo apenas **1 requisição** da cota diária do assinante.

---

## Endpoints Disponíveis

Todas as rotas `/v1/*` exigem autenticação via cabeçalho `X-API-Key` (ou assinatura validada via `X-RapidAPI-Proxy-Secret`) e devolvem cabeçalhos de cota: `X-RateLimit-Limit`, `X-RateLimit-Remaining` e `X-RateLimit-Plan`.

| Método | Rota | Autenticação | Descrição |
| :--- | :--- | :--- | :--- |
| `GET` | `/` | Pública | Serve a landing page comercial (`landing/index.html`). |
| `GET` | `/health` | Pública | Status do serviço, versão e integridade do SQLite. |
| `GET` | `/docs` | Pública | Documentação interativa Swagger / OpenAPI 3.1. |
| `GET` | `/v1/uso` | `X-API-Key` | Consulta plano contratado, limite e consumo do dia (UTC). |
| `POST` | `/v1/validar/cpf` | `X-API-Key` | Valida dígitos verificadores, higieniza, formata e identifica região fiscal. |
| `POST` | `/v1/validar/cnpj` | `X-API-Key` | Valida dígitos verificadores, higieniza, formata, extrai raiz e identifica matriz/filial. |
| `POST` | `/v1/validar/lote` | `X-API-Key` | Valida e higieniza até **500** documentos mistos (CPF e CNPJ) por chamada. |
| `POST` | `/v1/pix/payload` | `X-API-Key` | Gera código Pix Copia e Cola estático (BACEN EMV QR Code) com `CRC16-CCITT 0xFFFF`. |
| `POST` | `/v1/validar/ean` | `X-API-Key` | Valida GTIN/EAN-13 e EAN-8 ou calcula o dígito verificador de códigos base (12/7 dígitos). |

---

## Instalação e Execução Local

### 1. Criar ambiente virtual e instalar dependências com `uv`

```powershell
uv venv .venv
uv pip install --python .venv\Scripts\python.exe --link-mode=copy fastapi httpx pydantic uvicorn pytest
```

### 2. Emitir uma chave de acesso para teste ou cliente pagante

```powershell
.venv\Scripts\python.exe tools\gerar_chave.py --cliente "Empresa Cliente Ltda" --plano pro --email financeiro@empresa.com.br
```

Outras operações úteis da CLI:

```powershell
# Listar chaves emitidas e uso do dia atual
.venv\Scripts\python.exe tools\gerar_chave.py --listar

# Saída estruturada em JSON (ideal para automação pós-pagamento via Pix/Stripe/Kiwify)
.venv\Scripts\python.exe tools\gerar_chave.py --cliente "Loja Exemplo" --plano business --json

# Revogar chave por ID, prefixo ou valor completo
.venv\Scripts\python.exe tools\gerar_chave.py --revogar 1
```

### 3. Subir a API localmente

```powershell
.venv\Scripts\python.exe -m uvicorn validabr.app:app --app-dir src --reload --port 8000
```

Acesse:
- Landing Page + Testador Interativo: `http://127.0.0.1:8000/`
- Swagger OpenAPI: `http://127.0.0.1:8000/docs`
- Healthcheck: `http://127.0.0.1:8000/health`

### 4. Executar a suíte de testes automatizados

```powershell
.venv\Scripts\python.exe -m pytest -v
```

---

## Exemplos de Uso

### Validar CPF
```bash
curl -X POST http://127.0.0.1:8000/v1/validar/cpf \
  -H "Content-Type: application/json" \
  -H "X-API-Key: vbr_live_SUA_CHAVE" \
  -d '{"cpf": "529.982.247-25"}'
```

### Gerar Pix Copia e Cola (BACEN EMV + CRC16)
```bash
curl -X POST http://127.0.0.1:8000/v1/pix/payload \
  -H "Content-Type: application/json" \
  -H "X-API-Key: vbr_live_SUA_CHAVE" \
  -d '{
    "chave": "pix@suaempresa.com.br",
    "nome_recebedor": "Comercio Modelo Ltda",
    "cidade": "Sao Paulo",
    "valor": 39.00,
    "txid": "ASSINATURA01"
  }'
```

### Validar/Calcular EAN-13 ou EAN-8
```bash
curl -X POST http://127.0.0.1:8000/v1/validar/ean \
  -H "Content-Type: application/json" \
  -H "X-API-Key: vbr_live_SUA_CHAVE" \
  -d '{"codigo": "7891000315507"}'
```

---

## Deploy no Render

O repositório já inclui [`render.yaml`](render.yaml) configurado como Blueprint:

1. Suba o diretório `02_api_validabr` para um repositório Git (GitHub/GitLab).
2. No painel do **Render**, clique em **New +** → **Blueprint** e selecione o repositório.
3. O Render provisionará automaticamente o serviço `validabr-api` usando:
   - `buildCommand: pip install -r requirements.txt && pip install --no-deps .`
   - `startCommand: uvicorn validabr.app:app --host 0.0.0.0 --port $PORT`
   - `healthCheckPath: /health`
4. **Produção com persistência de chaves:** ao migrar para o plano `starter` no Render, ative o bloco `disk` comentado em `render.yaml` (`mountPath: /var/data` + `VALIDABR_DB_PATH=/var/data/validabr.db`) para preservar o arquivo SQLite entre deploys.
5. **Landing page separada (opcional):** a pasta `landing/` também pode ser publicada gratuitamente como **Static Site** no Render sem qualquer dependência de backend ou CDN externo.

---

## Listagem e Monetização no RapidAPI

1. Com a API publicada no Render (ex.: `https://validabr-api.onrender.com`), acesse **RapidAPI Studio** → **Add API Project**.
2. Em **Definition / OpenAPI**, importe diretamente `https://validabr-api.onrender.com/openapi.json`.
3. Em **Gateway / Security**, copie o **Proxy Secret** gerado pelo RapidAPI e configure no Render a variável de ambiente:
   ```text
   VALIDABR_RAPIDAPI_PROXY_SECRET=<seu_proxy_secret_do_rapidapi>
   ```
   Quando esse cabeçalho (`X-RapidAPI-Proxy-Secret`) chega validado em tempo constante (`hmac.compare_digest`), a API identifica o assinante via `X-RapidAPI-User` e aplica automaticamente a cota correspondente ao plano informado em `X-RapidAPI-Subscription`:
   - `BASIC` / `FREE` → `free` (100 req/dia)
   - `PRO` → `pro` (5.000 req/dia)
   - `ULTRA` / `MEGA` / `BUSINESS` → `business` (50.000 req/dia)
4. Configure os planos no RapidAPI Pricing:
   - **Basic (Free):** $0/mês — 100 req/dia
   - **Pro:** equivalente a **R$ 39/mês** (~$7.90 USD/mês) — 5.000 req/dia
   - **Ultra / Business:** equivalente a **R$ 119/mês** (~$23.90 USD/mês) — 50.000 req/dia
5. **Venda direta no Brasil (Pix/Cartão):** paralelamente ao RapidAPI, venda chaves diretas (`R$ 39/mês` e `R$ 119/mês`) via página comercial (`landing/index.html`) + gateway local (ex.: Kiwify/Stripe/Pix) emitindo chaves com `tools/gerar_chave.py --json`.
