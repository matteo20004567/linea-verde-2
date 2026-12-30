# Pubblicare la demo gratuita su Render

Il progetto e' configurato come servizio Python gratuito su Render. La demo usa
un indirizzo `onrender.com`; non occorre comprare un dominio. Il nome mostrato
nel sito resta **Linea Verde**.

## Prima di iniziare

- Crea un account GitHub e un account Render.
- Crea un repository GitHub **privato** e carica qui i file del progetto.
- Non caricare password, file `.env`, database locali o credenziali in GitHub.

Render pubblica da un repository Git collegato. In Render scegli **New > Blueprint**,
collega il repository e conferma il servizio `linea-verde-demo` con il piano
`Free`. Se il nome non e' disponibile, cambialo nel campo `name` di `render.yaml`
e nel dashboard: il link pubblico dipendera' dal nome assegnato da Render.

## Credenziali staff

Dopo aver creato il servizio, apri **Environment** nel dashboard Render e
aggiungi questi valori, usando password diverse e non riutilizzate (almeno 12
caratteri):

- `STAFF_OWNER_USERNAME` = `proprietario`
- `STAFF_OWNER_PASSWORD` = password scelta dal proprietario
- `STAFF_ANTONIO_USERNAME` = `antonio`
- `STAFF_ANTONIO_PASSWORD` = password scelta per Antonio

Salva le modifiche e attendi il nuovo deploy. Non mettere le password in
`render.yaml`, in GitHub o in messaggi pubblici. La configurazione locale di
Windows non viene trasferita automaticamente.

## Limiti della demo gratuita

- Il servizio puo' sospendersi dopo 15 minuti senza traffico e impiegare circa
  un minuto a riavviarsi alla visita successiva.
- Il filesystem del piano gratuito non e' persistente: domande modificate,
  segnalazioni e statistiche possono andare perse al riavvio, alla sospensione
  o a un nuovo deploy.
- Questo setup e' solo per prova; non usarlo per dati che devono essere
  conservati o come servizio affidabile senza migrare a storage persistente.

Un dominio personale si puo' collegare in seguito acquistandolo da un registrar;
per la demo gli utenti vedranno un indirizzo `onrender.com`.
