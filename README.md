# PhononTTS voor NVDA

PhononTTS is een NVDA-spraakdriver die de Phonon-engine in een apart Windows-proces uitvoert.

## Test-build

GitHub Actions bouwt `ptts_host.exe` en `ptts_ffi.dll` automatisch voor Windows x64 met de x86-64-v3-instructieset (AVX2 plus de overige vereiste CPU-functies) en statische MSVC-runtime. De testbuild is **niet digitaal ondertekend**. Code signing is bewust uitgesteld totdat het project en de build goed getest zijn.

## Model

Het gated Nederlandse model wordt niet in deze repository of in de NVDA-addon opgenomen. Gebruikers moeten zelf toegang aanvragen, de modelvoorwaarden accepteren en de bestanden downloaden via <https://huggingface.co/gradium/phonon-40m-nl>. Plaats het model in `synthDrivers/models/phonon-40m-nl/`. Zie `doc/Model-installatie.txt`.

De map `synthDrivers/models/` wordt door `.gitignore` uitgesloten en de package-stap sluit deze map altijd uit.

## Licenties

De componentlicenties en derde-partijvermeldingen staan in `LICENSE`, `LICENSES/`, `THIRD_PARTY_NOTICES.md` en `doc/Licentie-overzicht.txt`. De modellicentie is afzonderlijk CC BY-NC 4.0 en staat commercieel gebruik van het model niet toe.
