# Manuskript til Tænke-højt-test — BodyShift (The Body Shop)

Dette manuskript er udarbejdet til brugerafprøvning (*Think-Aloud Usability Test*) af **BodyShift** i faget Systemudvikling. Formålet er at afdække usability-problemer, uklar dansk tekst, ulogiske arbejdsgange og eventuelle fejl, når rigtige brugere løser realistiske hverdagsopgaver **uden hjælp**.

> **Vigtig tommelfingerregel for testlederen:**
> Fortæl **aldrig** testpersonen, hvilket menupunkt eller hvilken knap de skal trykke på. Opgaverne nedenfor er formuleret som realistiske mål — ikke som klik-guides.

---

## 1. Forberedelse før testpersonen kommer

1. **Nulstil demo-data** (hvis der er testet tidligere), så scenarier og notifikationer står rent:
   ```bash
   docker compose down -v
   docker compose up -d --build
   ```
2. **Testmiljø:**
   - **Del A (Butiksmedarbejder):** Åbn `http://localhost:8080` på smartphone (via `cloudflared tunnel --url http://localhost:8080`) eller i browser med mobilvisning (`375 px` bredde).
   - **Del B (Butikschef):** Åbn `http://localhost:8080` på laptop/desktop.
3. **Testbrugere** (adgangskode til alle: `BodyShiftDev2026!`):
   - Medarbejder: `freja@bodyshift.dk` (Freja Lindholm, 15 t/uge, *Erfaren*) — evt. `jasmina@bodyshift.dk` (*Åbne-/lukkeansvarlig*) til sammenligning.
   - Butikschef: `anna@bodyshift.dk` (Anna Jacobsen).
4. **Udstyr & formalia:**
   - Skærm-/lydoptager (kun hvis testpersonen giver samtykke).
   - Notesblok eller digitalt skema til **observatøren** (se afsnit 6).
   - Papirkort med opgaverne (én opgave pr. kort eller læst op én ad gangen).

---

## 2. Introduktion & Samtykke (oplæses for testpersonen — ca. 3 min)

> *"Hej [navn], tusind tak fordi du vil hjælpe os med at teste vores vagtplansystem **BodyShift**, som vi har udviklet til The Body Shop i Frederiksberg Centret.*
>
> *Det vigtigste at vide er, at **vi tester systemet — ikke dig**. Du kan ikke gøre noget forkert. Hvis noget er svært at finde eller virker forvirrende, så er det vores design, der skal forbedres, og det er præcis den slags feedback, vi leder efter.*
>
> *Mens du løser opgaverne, vil jeg bede dig om at **tænke højt hele tiden**: Sig hvad du kigger efter, hvad du forventer der sker, før du trykker på noget, og hvad du tænker, når du ser svaret på skærmen.*
>
> *Jeg sidder ved siden af som observatør og kommer ikke til at hjælpe eller guide dig undervejs — medmindre du sidder helt fast. Hvis du glemmer at tænke højt, minder jeg dig stille om det ved at spørge: 'Hvad tænker du lige nu?'*
>
> *Er det okay med dig, at vi tager noter [og evt. optager skærm/lyd] til vores eksamensprojekt? Du må til enhver tid stoppe, hvis du ikke har lyst mere.*
>
> *Har du nogle spørgsmål, før vi går i gang med en lille opvarmning?"*

---

## 3. Opvarmning (ca. 2 min)

Bed testpersonen åbne startsiden og logge ind:
- **Medarbejder-test:** Log ind som `freja@bodyshift.dk` / `BodyShiftDev2026!`.
- **Chef-test:** Log ind som `anna@bodyshift.dk` / `BodyShiftDev2026!`.

> **Spørgsmål under opvarmning:**
> *"Prøv at kigge på skærmen, før du klikker på noget. Hvad er dit førstehåndsindtryk? Hvad tænker du, du kan bruge dette system til?"*

---

## 4. Del A — Testopgaver for Butiksmedarbejder (Mobil, ca. 15–20 min)

*(Logget ind som **Freja Lindholm** — `freja@bodyshift.dk`)*

### Opgave A1: Få overblik over vagter og kolleger
> **Opgave til testpersonen:**
> *"Forestil dig, at du sidder i bussen på vej til studie og vil tjekke, hvornår du skal arbejde næste gang — og hvem af dine kolleger du skal på vagt sammen med. Find de oplysninger, og se også om du kan få dine vagter ind i din egen telefonkalender (f.eks. Apple eller Google Kalender)."*

- **Observatør-fokus:** Finder testpersonen nemt sine vagter, mødetid, pause og kolleger på samme vagt? Er `.ics`-kalenderfunktionen forståelig uden teknisk forklaring? Er der vandret scroll eller for små knapper på mobil?

### Opgave A2: Indmelde fravær / eksamen inden deadline
> **Opgave til testpersonen:**
> *"Du har lige fundet ud af, at du har en eksamen i næste måned [vælg en åben dato i næste måneds åbne planlægningsperiode]. Indmeld til chefen, at du ikke kan arbejde den dag."*

- **Observatør-fokus:** Forstår brugeren forskellen på *Utilgængelighed* og *Ferieønske* under *Fraværsanmodning* (tidl. *Utilgængelighed*)? Er deadline tydelig? Giver status og knapper mening efter indsendelse?

### Opgave A3: Bytte en vagt eller byde på en ledig vagt
> **Opgave til testpersonen:**
> *"Du vil gerne af med en af dine kommende vagter og spørge en kollega, om I kan bytte — eller tjekke, om der ligger nogle ledige vagter, du kan tage i stedet. Prøv at se dine muligheder og stil spørgsmål ved vagten, hvis du vil koordinere med kollegerne."*

- **Observatør-fokus:** Forstår brugeren, hvornår en kollega kan/ikke kan bytte? Er det tydeligt, hvorfor en kollega evt. er blokeret? Finder brugeren vagtchatten på den konkrete vagt, og er det tydeligt, at private telefonnumre ikke deles?

### Opgave A4: Læse officielle beskeder & skrive i chatten
> **Opgave til testpersonen:**
> *"Chefen har lagt en vigtig besked ud til butikken, og der er også kommet chatbeskeder. Find chefens officielle opslag, bekræft at du har læst det, og skriv derefter en direkte besked til Anna Jacobsen i chatten."*

- **Observatør-fokus:** Kan brugeren skelne mellem *Opslagstavle* og *Chat* (tidl. *Vagt- og teamchat*)? Opdages de røde notifikations-badges? Bliver læsekvittering (*Markér som læst* / *Leveret*/*Læst*) bemærket?

### Opgave A5: Stemple ind/ud og tjekke personlige timer
> **Opgave til testpersonen:**
> *"Du møder ind på arbejde nu (eller vil se dine registrerede timer for denne måned). Tjek hvordan du registrerer din arbejdstid, og se om der er en tidligere registrering, der mangler at blive godkendt."*

- **Observatør-fokus:** Forstår brugeren, om de har en vagt i dag eller ej? Er statusser (*Godkendt*, *Afventer godkendelse*, *Returneret*) forståelige på mobil?

### Opgave A6: Akut sygdom & fritidsro (indstillinger)
> **Opgave til testpersonen:**
> *"1) Forestil dig, at du vågner med feber og må melde dig syg til en kommende vagt — vis hvor du ville gøre det (du behøver ikke bekræfte helt til sidst, eller bekræft på en testvagt).*
> *2) Du vil gerne undgå at blive forstyrret af gruppechat på dine fridage og vil skifte til mørkt tema. Tilpas dine indstillinger."*

- **Observatør-fokus:** Opfatter brugeren sikkerhedspop-up'en ved sygemelding? Forstår brugeren, at kritiske vagtopdateringer ikke kan slås fra? Virker mørkt tema læsbart overalt?

---

## 5. Del B — Testopgaver for Butikschef (Desktop/Tablet, ca. 15–20 min)

*(Logget ind som **Anna Jacobsen** — `anna@bodyshift.dk`)*

### Opgave B1: Godkende fravær og sygemelding
> **Opgave til testpersonen:**
> *"Du sidder hjemme og åbner systemet for at tjekke, om der er medarbejdere, der har meldt ferie, utilgængelighed eller sygdom, som kræver din godkendelse. Find det og tag stilling til det — og tjek bagefter hele teamets fravær samlet for måneden."*

- **Observatør-fokus:** Finder chefen ud af, at godkendelser sker under *Fraværsanmodning* (tidl. *Utilgængelighed*, med rød badge), mens *Fraværskalender* kun er et samlet overblik? Giver den røde vs. grønne pop-up ved sygemelding mening?

### Opgave B2: Planlægge vagter, regeladvarsel & auto-planlægning
> **Opgave til testpersonen:**
> *"Åbn næste måneds vagtplankladde. Prøv først at oprette en vagt manuelt til en medarbejder (f.eks. en nyansat alene eller en åbnevagt), og prøv derefter at lade systemet hjælpe dig med at fylde kladden ud."*

- **Observatør-fokus:** Forstår chefen fejl-/advarselsteksterne (konkret regelårsag + nød-override vs. ikke-tilsidesættelig dobbeltbooking)? Giver knappen til auto-udfyldning og dens opsummering mening?

### Opgave B3: Godkende et vagtbytte & sende et driftsopslag
> **Opgave til testpersonen:**
> *"1) Tjek om der ligger vagtbytter, der venter på din godkendelse.*
> *2) Send en officiel besked ud kun til de medarbejdere, der har ansvar for at åbne/lukke butikken, og tjek hvem der har læst dine tidligere opslag."*

- **Observatør-fokus:** Finder chefen hurtigt godkendelseskøen og læsekvitteringslisten (*Læst / Mangler at læse*)?

### Opgave B4: Godkende timer og eksportere til `salary.dk`
> **Opgave til testpersonen:**
> *"Det er sidst på måneden, og du skal gøre lønnen klar. Tjek medarbejdernes indberettede timer, godkend eventuelle afvigelser, og få dannet den fil, der skal sendes til lønsystemet (salary.dk)."*

- **Observatør-fokus:** Giver rækkefølgen af sektionerne (godkendelser/eksport øverst, normtimer & budget nederst) mening? Forstår chefen blokeringen, hvis ikke alle registreringer er godkendt før eksport?

### Opgave B5: Oprette eller deaktivere en medarbejder
> **Opgave til testpersonen:**
> *"En ny medarbejder starter i butikken på deltid næste uge. Vis hvor du opretter profilen og giver vedkommende adgang — og hvor du fjerner adgangen igen, hvis en medarbejder stopper."*

- **Observatør-fokus:** Er engangsadgangskode-flowet og kompetencevalget forståeligt? Finder chefen deaktivering/genaktivering/sletning intuitivt?

---

## 6. Observationsskema (til observatøren under testen)

Udfyld én række pr. opgave under testen. Undgå at afbryde — notér tid, citater og konkrete problemer:

| Opgave | Fuldført? (Ja / Med besvær / Nej) | Tøven / forvirring (hvor & hvorfor?) | Direkte citat fra testperson | Alvorlighed (1 = Kosmetisk, 2 = Mindre, 3 = Kritisk) |
| --- | --- | --- | --- | --- |
| **A1** (Min vagtplan & `.ics`) | | | | |
| **A2** (Fraværsanmodning) | | | | |
| **A3** (Vagtbytte & vagtchat) | | | | |
| **A4** (Opslag & chat) | | | | |
| **A5** (Stempel & timer) | | | | |
| **A6** (Sygdom & indstillinger) | | | | |
| **B1** (Godkend fravær/sygdom) | | | | |
| **B2** (Vagtplan & auto-udfyld) | | | | |
| **B3** (Bytte & opslagstavle) | | | | |
| **B4** (Lønkontrol & CSV) | | | | |
| **B5** (Medarbejderprofil) | | | | |

---

## 7. Efterinterview / Debriefing (ca. 5 min)

Stil disse åbne spørgsmål, når alle opgaver er gennemført:

1. *"Hvad fungerede bedst for dig i systemet — og hvorfor?"*
2. *"Hvor blev du mest i tvivl, eller hvor gjorde systemet noget andet, end du forventede?"*
3. *"Var der ord, statusser eller advarsler, der virkede uklare eller svære at forstå?"*
4. *"Sammenlignet med en papirkalender i baglokalet og en WhatsApp-gruppe: Hvilke ting sparer tid her, og mangler der noget i din hverdag?"*
5. *"Hvis du kun måtte ændre én ting ved systemet i morgen, hvad skulle det så være?"*

> **Afslutning:** *"Tusind tak for din tid og ærlige feedback — det hjælper os rigtig meget med at gøre BodyShift endnu bedre til eksamen!"*

---

## 8. Efterbehandling (efter testen)

1. Saml alle noter fra observationsskemaet og grupper dem (f.eks. i `context/team/Brugertest/brugertest-resultater.md` og `context/team/mistakes/noter_til_vores_system_der_skal_rettes_op_på.md`).
2. Prioritér fund med **alvorlighed 3 (kritisk)** først, opret evt. en ny batch i `context/team/implementerings-batches.md` og `specs/001-bodyshift-mvp/tasks.md` (f.eks. **Batch 35: `T176`–`T182`** udarbejdet efter første tænke-højt-test), og kør `/speckit-implement` efterfulgt af en afsluttende verification.
