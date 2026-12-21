# Modbus Temperature Collector — integrazione Home Assistant

[![Validate](https://github.com/GiuseppeP96/ha-temperature-collector/actions/workflows/validate.yml/badge.svg)](https://github.com/GiuseppeP96/ha-temperature-collector/actions/workflows/validate.yml)
[![HACS Custom](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)](https://hacs.xyz/)

Integrazione per i moduli di acquisizione temperatura **Modbus RTU** su RS485 (eletechsup e compatibili). Si sceglie il modello e l'indirizzo: l'integrazione legge i canali e crea un sensore di temperatura solo per quelli con una sonda collegata.

La conformità alla [Integration Quality Scale](https://contributors.home-assistant.io/core/quality-scale/rules/) di Home Assistant fino al livello **Platinum** è documentata regola per regola in [`quality_scale.yaml`](custom_components/temperature_collector/quality_scale.yaml).

**Collaudata sul campo** su un impianto reale. La mappa dei registri dei modelli elencati proviene dai datasheet dei moduli: alla prima installazione di un modello conviene comunque confrontare i valori con un termometro di riferimento.

## Dispositivi supportati

| Modello | Canali | Sonde | Lettura | Intervallo valido |
|---|---|---|---|---|
| N4DSC08 | 8 | DS18B20 | FC04, registri 0–7 | −55…125 °C |
| AMDSG08 | 8 | DS18B20 | FC04, registri 0–7 | −55…125 °C |
| R4DCB08 | 8 | DS18B20 | FC03, registri 0–7 | −55…125 °C |
| NT28B16 | 16 | NTC 10K, 20K o 100K | FC03, registri 0–15 | −55…150 °C |

Per tutti i modelli il valore è un intero con segno a 16 bit in decimi di °C; `0x8000` indica sonda assente o in errore.

L'NT28B16 esiste in versioni per sonde NTC da 10K, 20K e 100K. Di base la conversione in temperatura avviene nel modulo: basta che la versione del modulo corrisponda alle sonde collegate. Una sonda con un valore nominale o un Beta diverso da quello del modulo dà temperature sbagliate senza alcun errore; in quel caso il canale si può leggere dalla resistenza con il Beta della sonda (Opzioni → Sonde NTC). Altri moduli con la stessa mappa di registri dovrebbero funzionare scegliendo il modello equivalente, ma non sono verificati. Non sono supportati i moduli PT100/termocoppia, che usano registri diversi.

## Casi d'uso

- Temperature di mandata e ripresa di UTA, collettori e circuiti idronici con sonde DS18B20 o NTC.
- Monitoraggio di locali tecnici e quadri elettrici con allarmi su soglia.
- Replica delle temperature locali su un Home Assistant remoto tramite il mirror MQTT, senza VPN.

## Prerequisiti

- Home Assistant 2026.12.0 o successivo.
- Collegamento RS485: adattatore USB/seriale sull'host di Home Assistant, oppure un convertitore Ethernet/RS485 (Modbus TCP o RTU su TCP).
- Indirizzo Modbus e velocità del modulo (valori di fabbrica: indirizzo 1, 9600 baud, 8N1). Ogni modulo sulla stessa linea deve avere un indirizzo diverso.

## Installazione

1. HACS → menu ⋮ → **Repository personalizzati** → `https://github.com/GiuseppeP96/ha-temperature-collector`, categoria **Integrazione**.
2. Installa «Modbus Temperature Collector» e riavvia Home Assistant.
3. **Impostazioni → Dispositivi e servizi → Aggiungi integrazione → Modbus Temperature Collector.**

In alternativa copia `custom_components/temperature_collector` in `config/custom_components` e riavvia.

### Parametri di configurazione

| Campo | Descrizione |
|---|---|
| Nome | Nome del dispositivo in Home Assistant. |
| Modello | Determina funzione Modbus, registri e numero di canali. |
| Indirizzo Modbus | Indirizzo di stazione del modulo, 1–247. |
| Tipo di connessione | `serial` (RS485 diretto), `tcp` (Modbus TCP) oppure `rtu_tcp` (frame RTU su TCP, tipico dei convertitori seriali). |
| Porta seriale, velocità | Solo per `serial`: per esempio `/dev/ttyUSB0`, 1200–115200 baud. Parità N, 8 bit, 1 stop. |
| Host, porta TCP | Solo per `tcp` e `rtu_tcp`. |

Prima di creare la voce l'integrazione legge tutti i canali: se il modulo non risponde compare «impossibile comunicare», se risponde ma rifiuta i registri compare «verifica il modello». Lo stesso modulo (connessione e indirizzo) non può essere configurato due volte.

### Opzioni

**Impostazioni → Dispositivi e servizi → Modbus Temperature Collector → Configura:**

- **Polling**:
  - intervallo di aggiornamento, 5–3600 s (predefinito 30 s);
  - **costante di tempo del filtro**, 0–3600 s (predefinito 0 = disattivato): filtro passa-basso (media mobile esponenziale) su tutti i canali, utile contro oscillazioni continue di qualche decimo. Il peso di ogni lettura dipende dal tempo realmente trascorso, quindi l'effetto non cambia con l'intervallo. Dopo una costante di tempo il sensore ha raggiunto circa il 63% di una variazione a gradino, dopo tre circa il 95%: con intervallo 30 s, un valore di 60–120 s smussa le oscillazioni senza ritardare troppo. Il filtro riparte dalla prima lettura dopo un riavvio e, per un canale, dopo ogni lettura mancante.
- **Sonde NTC** (solo NT28B16): per ogni canale, da dove arriva la temperatura:
  - **Scheda**: il registro temperatura, calcolato dal modulo con la sua curva (per esempio 20K B3950);
  - **Resistenza + Beta**: il registro resistenza (0x20–0x2F, 0,01 kΩ) convertito con R25 e Beta 25/85 della sonda, con l'equazione Beta 1/T = 1/T₂₅ + ln(R/R25)/B. Serve quando la sonda non ha la curva su cui è tarato il modulo: per esempio una 20K B4230 su un modulo 20K B3950 sbaglia di circa −1,6 °C a 0 °C e +2,8 °C a 60 °C.

  Un canale che il modulo riporta senza sonda resta senza sonda. Una resistenza 0 (cortocircuito) o 0xFFFF (circuito aperto) rende il sensore non disponibile. La **correzione del modulo non si applica** ai canali convertiti, perché agisce solo sul registro temperatura.
- **Mirror MQTT**: vedi la sezione dedicata.

**Riconfigura** (menu ⋮ della voce) permette di cambiare nome, modello, indirizzo e connessione senza eliminare la voce; la nuova configurazione viene provata prima di essere salvata.

## Entità e funzionamento

- Un dispositivo per modulo, con un sensore **Temperatura canale N** (classe `temperature`, °C, `measurement`) per ogni canale con sonda.
- Per ogni canale con sonda anche un'entità **Correzione canale N** (categoria configurazione, −10…+10 °C, passo 0,1): è la correzione memorizzata nel modulo, che la somma alla temperatura misurata. La scrittura usa FC06 ed è confermata rileggendo il registro; se il modulo non conferma, compare un errore. Le correzioni vengono rilette ogni 10 cicli e dopo ogni scrittura, quindi una modifica fatta con un altro strumento appare entro 10 cicli. Se il modulo rifiuta i registri di correzione, solo queste entità diventano non disponibili.

| Modello | Registri di correzione |
|---|---|
| N4DSC08, AMDSG08 | 0x00C0–0x00C7 |
| R4DCB08 | 0x0008–0x000F |
| NT28B16 | 0x0040–0x004F |
- **Aggiornamento dati**: a ogni intervallo una sola richiesta Modbus legge tutti i canali. Più moduli sulla stessa porta seriale o dietro lo stesso convertitore condividono una connessione e si alternano richiesta per richiesta, anche se sono voci diverse o di integrazioni diverse (schede relè Waveshare, gateway Aermec).
- Una sonda collegata dopo l'installazione ottiene il suo sensore alla lettura successiva, senza ricaricare l'integrazione. Una sonda scollegata, o un valore fuori intervallo, rende il sensore non disponibile.
- Se il modulo non risponde tutti i sensori diventano non disponibili; l'evento viene registrato una volta nel log, e una volta al ritorno.
- Dopo 5 letture consecutive fallite compare una **riparazione** in Impostazioni → Sistema → Riparazioni («non risponde» o «rifiuta la lettura»), che sparisce da sola alla prima lettura riuscita.
- **Diagnostica** scaricabile dal menu del dispositivo, con host, porta seriale e dati MQTT oscurati.

L'integrazione non fornisce azioni, condizioni o trigger propri: si usano quelli standard dei sensori.

## Esempi di automazione

Notifica se la mandata supera i 45 °C per 5 minuti:

```yaml
automation:
  - alias: "Mandata UTA troppo calda"
    triggers:
      - trigger: numeric_state
        entity_id: sensor.uta_temperatura_canale_1
        above: 45
        for: "00:05:00"
    actions:
      - action: notify.notify
        data:
          message: "Mandata UTA a {{ states('sensor.uta_temperatura_canale_1') }} °C"
```

Avviso se una sonda smette di rispondere:

```yaml
automation:
  - alias: "Sonda non disponibile"
    triggers:
      - trigger: state
        entity_id: sensor.uta_temperatura_canale_1
        to: "unavailable"
        for: "00:10:00"
    actions:
      - action: persistent_notification.create
        data:
          message: "La sonda del canale 1 non risponde da 10 minuti."
```

## Mirror MQTT per un Home Assistant remoto (opzionale)

Da Opzioni → «Mirror MQTT» l'integrazione pubblica le proprie entità su un broker MQTT con TLS e accetta i comandi dal broker. Serve a replicare le entità su un Home Assistant remoto (per esempio in cloud) senza VPN.

| Campo | Descrizione |
|---|---|
| Abilita il mirror MQTT | Attiva o disattiva la replica. |
| Host, porta del broker | Porta predefinita 8883 (TLS). |
| File CA, certificato e chiave client | Percorsi sull'host locale, per esempio `/config/certs/ca.crt`. CA vuota = certificati di sistema. Certificato e chiave vanno indicati insieme. |
| Verifica il certificato del broker | Attiva di default. Disattivala solo se il certificato del broker non è firmato dalla CA o non è emesso per il suo nome host (equivale a `reject_unauthorized: false` di Zigbee2MQTT): la connessione resta cifrata e il client si autentica con il suo certificato, ma un server che si spaccia per il broker non verrebbe riconosciuto. |
| Utente, password | Facoltativi. |
| Prefisso dei topic | Base dei topic di stato e comando (predefinito `ha_bridge`). |
| Prefisso di discovery | Quello dell'Home Assistant remoto (predefinito `homeassistant`). |
| Replica le entità di diagnostica | Disattivata di default. Attivala per replicare anche le entità della categoria diagnostica (per esempio gli allarmi degli Aermec); disattivandola, quelle già pubblicate vengono rimosse dal broker. |

- Usa un **client MQTT proprio** (aiomqtt, asyncio), non l'integrazione MQTT di Home Assistant. In locale non occorre configurare MQTT e non si creano entità MQTT duplicate.
- L'Home Assistant remoto deve avere l'integrazione MQTT collegata allo stesso broker, con lo stesso prefisso di discovery. Le entità compaiono da sole.
- Il form verifica che i file esistano, che i certificati siano validi e che il broker accetti l'accesso. In caso di errore la causa esatta (per esempio `CERTIFICATE_VERIFY_FAILED`) è scritta nel log di Home Assistant.
- Sono replicate le entità abilitate di tipo sensor, binary_sensor, climate, switch, number, select e button della voce.
- **Entità di diagnostica:** non vengono replicate, a meno di attivare «Replica le entità di diagnostica» nelle opzioni MQTT della voce. Disattivando l'opzione, quelle già pubblicate vengono rimosse dal broker alla connessione successiva. Cambiare credenziali, certificati o questa opzione non ricrea le altre entità nel cloud: solo un cambio di broker o di prefisso le sposta.
- Le entità **Correzione canale N** non vengono replicate e i comandi per esse dal broker sono ignorati: la taratura si fa solo in locale.
- I comandi ricevuti eseguono il servizio Home Assistant sull'entità locale, con gli stessi controlli di un comando dall'interfaccia. Sono accettati solo comandi per entità di questa voce; i comandi retained vengono ignorati.
- Disponibilità: un topic con last-will segna offline tutte le entità remote se l'integrazione o la rete cade. Dopo una riconnessione tutte le entità vengono ripubblicate.
- Disattivando il mirror, cambiando broker o prefisso, o eliminando la voce, i topic retained vengono cancellati dal broker e le entità spariscono dall'Home Assistant remoto. Se il broker non è raggiungibile in quel momento resta un avviso nel log e i topic restano sul broker.
- Gli identificativi coincidono con quelli del vecchio bridge Node-RED (`unique_id` `ha_bridge_<entity_id>`, `default_entity_id` uguale all'entity_id locale): nel cloud le entità mantengono lo stesso entity_id. Se si sostituisce il bridge, va spento per le stesse entità.
- Le modifiche fatte in locale si propagano subito al cloud, anche dopo l'attivazione del mirror: nome dell'entità, nome del dispositivo, disabilitazione o eliminazione (l'entità sparisce dal cloud). Le modifiche fatte mentre il mirror è spento vengono applicate alla riconnessione successiva. Cambiare l'entity_id locale crea invece un'entità nuova nel cloud, perché l'identificativo remoto deriva dall'entity_id (compatibilità con il vecchio bridge Node-RED): la cronologia e le personalizzazioni fatte nel cloud su quella entità vanno perse. Un nome personalizzato nel cloud ha la precedenza su quello inviato dal locale.
- I percorsi dei certificati e la password sono salvati nelle opzioni della voce.

## Limitazioni note

- Indirizzo, velocità e parità del modulo non sono modificabili dall'integrazione: vanno impostati con altri strumenti.
- I datasheet di R4DCB08 e NT28B16 sono contraddittori sul valore 0 della correzione («0 disattiva la correzione» e «vietato scrivere 0x0000»). L'integrazione accetta 0: verifica sul tuo modulo che azzerare la correzione funzioni.
- La correzione è un valore in °C: con Home Assistant configurato in °F viene comunque mostrata e scritta in °C.
- La linea RS485 ammette un solo master: non usare in parallelo ESPHome, Node-RED o un BMS sulla stessa linea.
- L'intervallo NTC dell'NT28B16 è una scelta prudente, non un dato del datasheet. L'AMDSG08 non documenta il valore di errore: si assume `0x8000`.
- La resistenza NTC dell'NT28B16 (registri 0x20–0x2F) si usa solo per la conversione Beta: non è un sensore, ma compare nella diagnostica. Il registro arriva al massimo a 655,35 kΩ: con sonde 100K sotto i −15 °C circa il valore satura.
- L'equazione Beta con B25/85 è esatta a 25 e 85 °C; lontano da quell'intervallo (sotto 0 °C) l'errore può arrivare a qualche decimo di grado rispetto alla tabella R/T del costruttore.
- I moduli non sono rilevabili automaticamente: indirizzo e connessione vanno inseriti a mano.

## Risoluzione dei problemi

| Sintomo | Cosa controllare |
|---|---|
| «Impossibile comunicare» | Porta seriale corretta (`ls /dev/serial/by-id`), velocità, indirizzo, fili A/B invertiti, alimentazione del modulo, resistenza di terminazione su linee lunghe. |
| «Verifica il modello» / riparazione «rifiuta la lettura» | Il modello scelto non corrisponde al modulo, oppure un altro dispositivo usa lo stesso indirizzo. Usa **Riconfigura**. |
| Valori a scatti o letture perse | Intervallo troppo basso con molti moduli sulla linea; un altro master sulla stessa linea. |
| Sensore non disponibile | Sonda scollegata o guasta (`0x8000`), oppure valore fuori intervallo. |
| Entità non visibili nel cloud | Prefisso di discovery diverso da quello dell'HA remoto, broker irraggiungibile (vedi log), entità disabilitata in locale. |

Per segnalare un problema allega la diagnostica e il log con:

```yaml
logger:
  logs:
    custom_components.temperature_collector: debug
    pymodbus: info
```

## Rimozione

1. **Impostazioni → Dispositivi e servizi → Modbus Temperature Collector →** menu ⋮ della voce **→ Elimina.** Se il mirror MQTT è attivo, le entità vengono rimosse anche dall'Home Assistant remoto.
2. Per disinstallare il codice: HACS → Modbus Temperature Collector → **Rimuovi**, poi riavvia Home Assistant.

## Sviluppo

```sh
pip install -r requirements_test.txt
python -m mypy custom_components
python -m pytest --cov=custom_components/temperature_collector
```

`modbus_line.py` e `cloud_mqtt.py` sono copie di [ha-shared](https://github.com/GiuseppeP96/ha-shared): si modificano lì e si copiano con `sync.sh`. La CI verifica che le copie siano identiche.
