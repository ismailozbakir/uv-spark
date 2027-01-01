<p align="center">
  <img src="assets/banner.svg" alt="uv-spark banner" width="100%">
</p>

<h1 align="center">
  <img src="assets/logo.svg" alt="uv-spark logo" width="38" height="38" valign="middle">
  &nbsp;uv-spark
</h1>

<p align="center">
  <a href="README.md"><strong>English</strong></a> | <strong>Türkçe</strong>
</p>

---

**`uv-spark`**, [uv](https://astral.sh) altyapısı üzerine inşa edilmiş, harici hiçbir şablon motoruna ihtiyaç duymayan çapraz platform Python (`bootstrap.py`) ve Windows PowerShell (`bootstrap.ps1`) proje oluşturma aracıdır. Yalnızca boş kütüphane iskeleti üreten klasik Cookiecutter veya Copier şablonlarının aksine; tek komutla **CLI, Web/API, Terminal (TUI), Masaüstü ve Mobil uygulamaları** kilitli `uv.lock` ortamı, yapay zekâ kodlama asistanı kuralları (`AGENTS.md`), çevrimdışı test paketleri ve yerel işletim sistemi kurulum sihirbazlarıyla birlikte hazırlar.

## `uv-spark` Neden Fark Yaratır?

| Özellik | Standart `uv` Şablonları (Cookiecutter / Copier) | `uv-spark` |
| :--- | :--- | :--- |
| **Şablon Motoru** | `cookiecutter` veya `copier` + Jinja2 gerektirir | **Sıfır dış bağımlılık** (`bootstrap.py` + yerel `bootstrap.ps1`) |
| **Başlatıcı Eşitliği** | Tek dil/motor bağımlılığı | Python ve PowerShell başlatıcıları **bayt düzeyinde birebir aynı** dosyaları üretir |
| **Arayüz Yığınları** | Sadece boş paket yapısı | **6 tam arayüz yığını** (`streamlit`, `textual`, `fastapi`, `desktop`, `mobile`, `gradio`) + CLI çekirdeği |
| **Masaüstü Derleme & Kurulum** | Manuel yapılandırma gerekir | **PyInstaller + Nuitka C derlemesi** + **Inno Setup (`Setup.exe`), `.dmg`, `.deb`, `.sh`** |
| **Mobil & Donanım Erişimi** | Desteklenmez | **Flet (Flutter) mobil yığını**, ekran profilleri ve 3 katmanlı Bluetooth/NFC/sensör altyapısı |
| **AI Agent Kuralları** | Yok | Soğuk başlangıç sızıntılarını ve mimari bozulmayı önleyen **`AGENTS.md` + `ADR-0001`** |
| **Çevrimdışı Kalite Kapıları** | Temel `pytest` | **%100 çevrimdışı** `ruff check`, `ruff format --check`, `compileall`, `pytest` ve yerel `pre-commit` |

## Gereksinimler

- **Python 3.12+**
- **[uv](https://astral.sh)** (`0.5+` önerilir)
- **Git** (`user.name` ve `user.email` ayarlı)

## Hızlı Başlangıç

### 1. `uv-spark` Deposunu Klonlayın

```bash
git clone https://github.com/ismailozbakir/uv-spark
cd uv-spark
```

### 2. Çapraz Platform (`bootstrap.py` — Windows, Linux, macOS)

```bash
uv run bootstrap.py my-api
uv run bootstrap.py batch-eval --platforms windows,linux --with-worker-pool
uv run bootstrap.py web-portal --ui fastapi
uv run bootstrap.py mac-win-tool --platforms windows,macos --ui textual
uv run bootstrap.py desktop-tool --platforms windows,macos --ui desktop --release-mode nuitka-onefile
uv run bootstrap.py field-app --platforms all --ui mobile
uv run bootstrap.py echo-bot --ui gradio
uv run bootstrap.py ai-studio --platforms all --ui streamlit --with-worker-pool
```

### 3. Windows Yerel PowerShell (`bootstrap.ps1`)

```powershell
.\bootstrap.ps1 my-api
.\bootstrap.ps1 batch-eval -Platforms windows,linux -WithWorkerPool
.\bootstrap.ps1 web-portal -Ui fastapi
.\bootstrap.ps1 mac-win-tool -Platforms windows,macos -Ui textual
.\bootstrap.ps1 desktop-tool -Ui desktop -ReleaseMode nuitka-onedir
.\bootstrap.ps1 field-app -Ui mobile
.\bootstrap.ps1 echo-bot -Ui gradio
.\bootstrap.ps1 ai-studio -Platforms all -Ui streamlit -WithWorkerPool
```

## Komut Satırı Parametreleri

| Python (`bootstrap.py`) | PowerShell (`bootstrap.ps1`) | Açıklama |
| :--- | :--- | :--- |
| `project_name` | `-ProjectName` | Yeni proje klasör adı (`[A-Za-z0-9][A-Za-z0-9._-]*`; Windows ayrılmış cihaz adları engellenir). |
| `--platforms ...` | `-Platforms ...` | CI ve ADR-0001 hedef işletim sistemleri: `windows`, `linux`, `macos` veya `all` (varsayılan: `Windows`). |
| `--ui <yigin>` | `-Ui <yigin>` | İsteğe bağlı arayüz yığını: `streamlit`, `textual`, `fastapi`, `desktop`, `mobile`, `gradio` (varsayılan: arayüzsüz). |
| `--release-mode <mod>` | `-ReleaseMode <mod>` | Masaüstü GitHub Release yayın modu (`--ui desktop` ile): `onefile` (varsayılan), `onedir`, `nuitka-onefile`, `nuitka-onedir`. |
| `--with-worker-pool` | `-WithWorkerPool` | Sıfır bağımlılıklı SQLite kalıcı `AsyncWorkerPool` motorunu ve testlerini ekler. |
| `--template-dir <yol>` | `-TemplateDir <yol>` | `AGENTS.md`, `worker_pool.py`, `test_worker_pool.py` şablonlarının bulunduğu dizin. |
| `--output-dir <yol>` | `-OutputDir <yol>` | Yeni projenin oluşturulacağı üst dizin (varsayılan: `<betik_dizini>/projects`). |

## Masaüstü Paketleme ve Yerel Kurulum Sihirbazları (`--ui desktop`)

- **Taşınabilir (Portable) Paketler (`uv run just package`):**
  ```bash
  uv run just package [onedir|onefile|nuitka-onedir|nuitka-onefile] [--run]
  ```
- **Yerel İşletim Sistemi Kurulum Sihirbazları (`uv run just installer`):**
  ```bash
  uv run just installer [pyinstaller|nuitka] [--no-winget]
  ```
  - **Windows:** Inno Setup ile `dist/<proje>-Setup.exe` kurulum sihirbazı üretir (eksikse `winget` ile otomatik kurar; `--no-winget` ile kapatılabilir).
  - **macOS:** Yerleşik `hdiutil` ile sıkıştırılmış `dist/<proje>-<versiyon>.dmg` disk kalıbı oluşturur.
  - **Linux:** `.tar.gz` arşivi, SHA-256 doğrulamalı kendi kendini açan `-linux-installer.sh` (`--uninstall`) ve `dpkg-deb` varsa resmi `.deb` paketi üretir.

## Mobil Geliştirme ve 3 Katmanlı Donanım Erişimi (`--ui mobile`)

```bash
uv run just run              # android (412x915) veya .env içindeki APP_VIEWPORT
uv run just run iphone       # 393x852
uv run just run compact      # 375x667
uv run just run tablet       # 768x1024
uv run just run 480x960      # istediğiniz özel GENİŞLİKxYÜKSEKLİK
uv run just build-mobile apk # apk, aab, ipa, web, windows, linux, macos
```

`pyproject.toml` (`[tool.flet]`) ve `mobile/extensions/` dizini 3 katmanlı yerel donanım erişimini hazır sunar: yerleşik sensör eklentileri (`flet-camera`, `flet-geolocator`), yerel OS köprüleri (`pyjnius` / `pyobjus` ile Bluetooth ve NFC) ve özel Flutter eklentileri.

## Oluşturulan Projelerdeki Günlük `just` Kısayolları

```bash
uv run just              # tüm mevcut komutları listeler
uv run just run          # uygulamayı veya seçilen arayüzü başlatır
uv run just test         # çevrimdışı pytest test paketini çalıştırır
uv run just lint         # ruff check, ruff format --check ve compileall denetimini koşar
uv run just fmt          # ruff format ile kodu otomatik biçimlendirir
uv run just check        # tüm lint, format ve test kapılarını tek komutla çalıştırır
uv run just bump 0.2.0   # testleri koşar, SemVer sürümünü yükseltir, CHANGELOG.md günceller
```

## Lisans

[MIT](LICENSE)
