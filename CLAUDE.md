# Dijital Otomasyon Ofisi

Web tabanlı, ajanlarla çalışan bir "dijital otomasyon mühendislik firması".
Kullanıcı alttaki prompt çubuğuna bir iş yazar (ör. "Ekteki EPLAN projesi için teklif ve PLC yazılımı hazırla").
Proje Müdürü ajanı işi görevlere böler, görevleri ortak görev panosuna yazar; uzman ajanlar
yeteneklerine uyan görevleri **kendileri üstlenir**, sonuçlarını ortak Proje Dosyası'na yazar.
Arayüz, ajanları bir ofiste masalarında çalışırken canlı gösterir.

Alan: Siemens S7-1200/1500 PLC (LAD/SCL), WinCC Unified HMI, EPLAN elektrik projeleri,
malzeme listesi (BOM) ve fiyatlandırma/teklif (Excel).

## Önce oku
- `docs/TASARIM.md` — mimari, veri modeli, görev yaşam döngüsü, ajan kartları, WebSocket olayları
- `docs/GELISTIRME_PLANI.md` — sprintler ve her sprintin "bitti" kriterleri. **Hangi sprintte olduğumuzu buradan kontrol et.**

## Teknoloji yığını
- Backend: Python 3.12, FastAPI, WebSocket, SQLAlchemy 2 + Alembic, PostgreSQL 16, Redis (pub/sub)
- Ajan çalışma ortamı: Anthropic Python SDK (Messages API) + kendi araç döngümüz (`app/agents/claude_executor.py`,
  `TASARIM.md` §5.1); `LLM_MODE=fake` iken kartın `fake` bloğu çalışır (anahtarsız geliştirme). Dış araçlar MCP sunucuları olarak (Sprint 4+)
- Frontend: React + TypeScript + Vite, Zustand (durum), TailwindCSS; ofis sahnesi önce CSS grid, gerekirse PixiJS
- Excel: openpyxl (formüllü şablon)
- TIA köprüsü (sonraki faz): Windows üzerinde C# / .NET, TIA Portal Openness, MCP üzerinden erişilir
- Geliştirme ortamı: docker-compose (postgres, redis); backend ve frontend yerelde çalışır

## Klasör yapısı
```
backend/app/
  api/          # REST + WebSocket uç noktaları
  board/        # görev panosu: oluşturma, bağımlılık çözme, üstlenme (claim), lease
  agents/       # ajan kartları (registry), worker/supervisor, executor'lar (fake, claude), yerleşik araçlar
  llm/          # LLM istemcisi (Anthropic + testler için ScriptedLLMClient), fiyat tablosu
  project/      # Proje Dosyası okuma/yazma, şemalar, versiyonlama
  events/       # olay yayını (Redis pub/sub -> WebSocket)
  models/       # SQLAlchemy modelleri
  schemas/      # Pydantic şemaları (API + Proje Dosyası bölümleri)
backend/alembic/  # migration'lar (versions/ altında, 0001_baseline ...)
backend/tests/    # backend testleri (pytest); ayrı ofis_test veritabanını kullanır
backend/tests/fixtures/cards/  # testlerin sahte ajan kartları (ajan-a/b/c)
agents/
  cards/        # her ajan için bir YAML kartı (yeni ajan = yeni kart)
  prompts/      # ajan sistem prompt'ları (.md)
generators/     # deterministik dönüştürücüler: PLC IR -> SCL / SimaticML, HMI IR -> ekran, BOM -> Excel
mcp_servers/    # eplan_reader, pricing_db, excel_writer, (sonra) tia_bridge
frontend/src/
  office/       # ofis sahnesi, ajan masaları, durum balonları
  board/        # kanban görev panosu
  prompt/       # alttaki prompt çubuğu
  approvals/    # onay kutusu
tests/golden/    # generator altın çıktıları (Sprint 6+)
docker/postgres/init/  # ilk açılışta çalışan SQL (ofis_test veritabanını oluşturur)
```

## Komutlar
İlk kurulum (bir kez):
```
cp .env.example .env
cd backend && uv sync              # Python 3.12 + bağımlılıklar
cd frontend && npm install
```
Günlük:
```
docker compose up -d                                   # postgres (ofis + ofis_test) + redis
cd backend && uv run alembic upgrade head              # migration'ları uygula
cd backend && uv run uvicorn app.main:app --reload     # http://localhost:8000  (/health, /docs)
cd frontend && npm run dev                             # http://localhost:5173  (/health, /api, /ws backend'e proxy)
cd backend && uv run python -m app.agents.supervisor   # her kart için `workers` adet worker süreci
cd backend && uv run python -m app.agents.worker --card proje-okuyucu   # tek worker (hata ayıklama)
```
Kontroller:
```
cd backend && uv run pytest                  # testler (ofis_test DB'sini kullanır; -m live gerçek API)
cd backend && uv run ruff check . ../generators ../mcp_servers && uv run ruff format --check . ../generators ../mcp_servers
cd backend && uv run mypy app tests ../generators ../mcp_servers
cd frontend && npm run lint && npm run build
cd frontend && npm run e2e                  # tarayıcı kontrolü (backend + supervisor + dev sunucusu açıkken)
cd backend && uv run pytest -m live          # gerçek API testi (ANTHROPIC_API_KEY gerekli; varsayılan olarak atlanır)
cd backend && uv run alembic revision --autogenerate -m "aciklama"   # yeni migration
cd backend && uv run alembic check           # model ile migration'lar uyumlu mu (testte de kontrol edilir)
```
Araçlar (depo kökünden; `mcp_servers` backend ortamını kullanır):
```
uv run --project backend python -m mcp_servers.pricing_db import fiyat.xlsx --source "Distribütör X 2026/10"
uv run --project backend python -m mcp_servers.pricing_db lookup 3RT2015-1BB41
uv run --project backend python -m mcp_servers.eplan_reader.compare projeler/* --detay   # BOM eşleşme oranı
uv run --project backend python -m mcp_servers.eplan_reader --root <klasör>              # MCP sunucusu (stdio)
cd backend && uv run python tests/fixtures/projects/make_fixtures.py                    # sentetik test projeleri
```

## Değişmez kurallar
1. **LLM asla doğrudan SimaticML/XML, .sd veya TIA dosyası yazmaz.** Ajanlar bir ara format (IR, JSON) üretir;
   `generators/` altındaki deterministik, test edilmiş kod bunu hedef formata çevirir.
2. **Güvenlik fonksiyonları insan onayı olmadan kesinleşmez.** Acil stop, safety (F-) blokları, kilitlemeler
   her zaman `waiting_approval` durumundan geçer. Ajan bunları sadece önerir ve işaretler.
3. **Ajanlar birbirine doğrudan mesaj atmaz.** Tüm koordinasyon görev panosu ve Proje Dosyası üzerinden olur.
   Her değişiklik bir olay (event) olarak kaydedilir; kim, neyi, ne zaman değiştirdi izlenebilir olmalı.
4. **Yeni ajan eklemek kod değişikliği gerektirmemeli.** Kart (YAML) + prompt yeterli olmalı.
   Kayıt sistemine özel `if agent == ...` mantığı ekleme.
5. **Fiyatların kaynağı ve tarihi her zaman saklanır.** Kaynaksız fiyat Excel'e "doğrulanmadı" olarak düşer.
6. Görev üstlenme atomik olmalı (`SELECT ... FOR UPDATE SKIP LOCKED`); her görevin lease süresi ve
   yeniden deneme sınırı vardır.
7. Her görevin token/maliyet bütçesi vardır; aşılırsa görev `failed` olur, sessizce devam etmez.

## Kod kuralları
- Kod, değişken ve API isimleri İngilizce; kullanıcıya görünen arayüz metinleri Türkçe.
- Backend: type hint zorunlu, Pydantic ile doğrulama, ruff + mypy temiz.
- Her board/generator değişikliği testle gelir. Generator'lar için `tests/golden/` altında altın çıktı testleri.
- LLM çağrıları testlerde sahte (fake) istemciyle çalışır; gerçek API çağrısı sadece `-m live` işaretli testlerde.
- Gizli anahtarlar `.env` içinde; `.env` asla commit edilmez, `.env.example` güncel tutulur.

## Çalışma şekli
- Bir sprinte başlamadan `docs/GELISTIRME_PLANI.md` içindeki ilgili bölümü oku, bitirince "bitti" kriterlerini
  tek tek doğrula ve plandaki onay kutularını işaretle.
- Mimari bir kararı değiştirirsen `docs/TASARIM.md`'yi de güncelle.
