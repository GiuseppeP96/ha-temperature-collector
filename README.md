# Modbus Temperature Collector — integrazione Home Assistant

Integrazione custom che configura automaticamente i termometri dei moduli di acquisizione temperatura Modbus RTU. Si sceglie il modello e l'indirizzo: i sensori vengono creati solo per i canali con una sonda collegata.

**Non ancora collaudata su hardware reale.** Gli indirizzi dei registri provengono dai datasheet dei moduli. Il primo test va fatto confrontando i valori con un termometro di riferimento.

## Modelli supportati

| Modello | Canali | Sonde | Lettura |
|---|---|---|---|
| N4DSC08 | 8 | DS18B20 | FC04, registri 0–7 |
| AMDSG08 | 8 | DS18B20 | FC04, registri 0–7 |
| R4DCB08 | 8 | NTC | FC03, registri 0–7 |
| NT28B16 | 16 | NTC | FC03, registri 0–15 |

Per tutti i modelli il valore è un intero con segno a 16 bit in decimi di °C. Il valore `0x8000` indica sonda assente o in errore.

## Come funziona

1. **Aggiungi integrazione** → «Modbus Temperature Collector», scegli nome, modello, indirizzo Modbus (1–247, default di fabbrica 1) e tipo di connessione.
2. Inserisci la porta seriale e la velocità (default 9600 8N1), oppure host e porta per Modbus TCP / RTU su TCP.
3. L'integrazione legge una volta tutti i canali. Se il modulo non risponde o rifiuta la lettura (modello sbagliato) il form lo segnala.
4. Viene creato un dispositivo con un sensore di temperatura per ogni canale con sonda.

Una lettura sola per ciclo copre tutti i canali (intervallo predefinito 30 s, modificabile da Opzioni). Una sonda collegata in seguito compare senza ricaricare l'integrazione. Una sonda scollegata rende il sensore non disponibile.

Più moduli sulla stessa linea RS485 (o dietro lo stesso convertitore TCP) condividono un'unica connessione con le richieste serializzate, anche se appartengono a voci di configurazione diverse. Ogni modulo deve avere un indirizzo diverso.

## Limiti

- Sola lettura: nessuna scrittura (correzione offset, indirizzo, velocità) dall'integrazione.
- Intervalli di validità: DS18B20 −55…125 °C, NTC −55…150 °C. Valori fuori intervallo diventano non disponibili. Per gli NTC l'intervallo è una scelta prudente, non un dato del datasheet.
- Il modello AMDSG08 non documenta il valore di errore: si assume `0x8000` come per N4DSC08.
- La resistenza NTC (registri 0x20 dell'NT28B16) non è esposta.

## Installazione

HACS → repository personalizzato → `https://github.com/GiuseppeP96/ha-temperature-collector` (categoria Integrazione), oppure copia `custom_components/temperature_collector` in `config/custom_components` e riavvia.

Richiede Home Assistant 2026.12.0 o successivo e `pymodbus>=3.13.1`.
