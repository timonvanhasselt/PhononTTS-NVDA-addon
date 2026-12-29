# Phonon TTS (Nederlands)

Nederlandse spraaksynthesizer voor NVDA op basis van Gradium Phonon. Werkt offline.

## Gebruik

Kies de synthesizer met NVDA+Ctrl+S. Stem, snelheid, snelheidsboost en volume stel je in bij de spraakinstellingen.

- Stemmen: Annemiek, Eva, Ingrid, Maarten, Rutger en Thijs.
- Snelheid 50 is normaal tempo en 100 is 2,5x. Snelheidsboost maakt elke stand 1,6x zo snel (stand 100 is dan 4x).

## Problemen

De spraakengine draait in een apart proces (ptts_host.exe). Loopt die vast, dan wordt hij herstart. Na drie storingen binnen een minuut schakelt NVDA tijdelijk over op eSpeak.

Meldingen staan in het NVDA-logboek (NVDA+F1) en beginnen met "Phonon".

Vereist een processor die de DLL ondersteunt en 64-bits NVDA.
