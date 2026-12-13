# Implementeringsrækkefølge (Batches til `/speckit-implement`)

Denne liste indeholder samtlige **182 tasks (`T001`–`T182`)** fra `specs/001-bodyshift-mvp/tasks.md` opdelt i **35 sammenhængende batches** i den præcise rækkefølge, de skal køres med `/speckit-implement`.

Kør én batch ad gangen, godkend agentens opsummering af ændrede filer op mod de relevante testresultater og løbende manuel afprøvning i browseren, og commit før næste batch startes.

Skriv altid dette efter `/speckit-implement TXXX-TXXX`:
`Kør relevante tests til sidst og giv mig en kort oversigt over ændrede filer, testresultat og hvad jeg evt. bør tjekke manuelt i browseren, før jeg committer.`

Eks. `speckit-implement T039-T046 - Kør relevante tests til sidst og giv mig en kort oversigt over ændrede filer, testresultat og hvad jeg evt. bør tjekke manuelt i browseren, før jeg committer.`

---

## Del 1: Fundament (Phase 1–2)

- [x] **Batch 1 — `/speckit-implement T001-T008`**
  - *Phase 1 (Setup):* Mappestruktur, `docs/prompt-log.md`, `.gitignore`, `.env.example`, backend/frontend opsætning, PWA-manifest/Service Worker, Nginx og `docker-compose.yml`.
- [x] **Batch 2 — `/speckit-implement T009-T014`**
  - *Phase 2 (Foundational — del 1):* Konfiguration, komplet PostgreSQL 17-skema (`001_schema.sql`, 31 tabeller), connection pool, `UnitOfWork`, domænefejl og kerne-repositories.
- [x] **Batch 3 — `/speckit-implement T015-T019`**
  - *Phase 2 (Foundational — del 2):* Kerne-services (`health`, `store_settings`, `notifications`), fejl-mappers, RBAC-dependencies, WebSocket-gateway, FastAPI bootstrap og seed-data.
- [x] **Batch 4 — `/speckit-implement T020-T021`**
  - *Phase 2 (Foundational — del 3):* 3-lags AST-grænsetest, `pytest`-fixtures samt frontend API-klient, WebSocket-hook, auth-/notifikationskontekst og app-skal.

---

## Del 2: Wave 1A — Brugeradgang, vagtplan, lovkrav & kalendersynk (Must Have)

- [x] **Batch 5 — `/speckit-implement T022-T027`**
  - *Phase 3 (`US-01`):* Medarbejderprofiler, normtimer, kompetencer, engangsadgangskode og øjeblikkelig deaktivering + tests.
- [x] **Batch 6 — `/speckit-implement T028-T032`**
  - *Phase 4 (`US-02`):* Sikker login med `HttpOnly`-sessions, tvunget adgangskodeskift ved første login og GDPR-sikker kollegaoversigt + tests.
- [x] **Batch 7 — `/speckit-implement T033-T038`**
  - *Phase 5 (`US-03`):* Planlægningsperioder med deadline-notifikation, indmelding af utilgængelighed/ferieønsker og låsning efter deadline + tests.
- [X] **Batch 8 — `/speckit-implement T039-T046`**
  - *Phase 6 (`US-04`):* Vagtplankladde (dag/uge/måned), danske helligdage, 3 typer bemandingshuller og åbningstidsindstillinger + tests.
- [X] **Batch 9 — `/speckit-implement T047-T050`**
  - *Phase 7 (`US-05` — del 1):* Alle 7 arbejdstids- og kompetenceregler i `business/rules/` samt integration og logget nød-override i `ScheduleService`.
- [X] **Batch 10 — `/speckit-implement T051-T055`**
  - *Phase 7 (`US-05` — del 2):* Validerings-API, dansk advarsels-/override-modal i planlæggeren samt alle grænse- og integrationstests for regelmotoren.
- [X] **Batch 11 — `/speckit-implement T056-T059`**
  - *Phase 8 (`US-06`):* 1-kliks udgivelse af vagtplan som SSOT, ændringsnotifikationer, `< 4 ugers` varsel/override-bekræftelser (*Accepter*/*Afvis*) og annullering af ventende bytter + tests.
- [X] **Batch 12 — `/speckit-implement T060-T066`**
  - *Phase 9 (`US-07`):* Mobiloptimeret *"Min vagtplan"*, *"Teamoversigt"* og privat RFC 5545 `.ics`-kalendersynkronisering med token-rotation + tests.

---

## Del 3: Wave 1B — Vagtbytte, akut sygdom, vagtchat & drift (Must Have)

- [X] **Batch 13 — `/speckit-implement T067-T072`**
  - *Phase 10 (`US-10`):* Forhåndsvaliderede 1-til-1-bytter, overdragelser, *Ledige vagter*, smarte kollegaforslag, udløbstider og statussporing + tests.
- [X] **Batch 14 — `/speckit-implement T073-T076`**
  - *Phase 11 (`US-11`):* 1-kliks godkendelse/afvisning af vagtbytter for butikschef med atomisk vagtopdatering og `.ics`-tombstones + tests.
- [X] **Batch 15 — `/speckit-implement T077-T082`**
  - *Phase 12 (`US-12`):* Akut sygemelding (én/flere vagter), chef-godkendelse (`AFVENTER_CHEF`) og 15-minutters fortrydelsesfrist + tests.
- [X] **Batch 16 — `/speckit-implement T083-T086`**
  - *Phase 13 (`US-13`):* 1-kliks frigivelse af godkendt sygemeldt vagt som *"Ledig grundet Sygdom"* med målrettet haste-notifikation + tests.
- [X] **Batch 17 — `/speckit-implement T087-T092`**
  - *Phase 14 (`US-14`):* Kontekstbaseret vagtchat på enkelvagter, adgangsstyring, læsebeskyttet arkiv og direkte *"Overtag"*-knap + tests.
- [X] **Batch 18 — `/speckit-implement T093-T098`**
  - *Phase 15 (`US-15`):* Dedikeret opslagstavle til officielle driftsbeskeder med målgruppevalg og læsekvitteringer + tests.
- [X] **Batch 19 — `/speckit-implement T099-T104`**
  - *Phase 16 (`US-16`):* 1-til-1-beskeder, butiksgruppechat, brugerstyret fritidsro og W3C Web Push (VAPID) + tests.

---

## Del 4: Wave 1C — Tidsregistrering, løngrundlag & MVP-godkendelse (Must Have)

- [X] **Batch 20 — `/speckit-implement T105-T110`**
  - *Phase 17 (`US-18`):* Aktiv ind-/udstempling, ±5 min auto-godkendelse, afvigelsesanmodninger og personlig mobil timeoversigt + tests.
- [X] **Batch 21 — `/speckit-implement T111-T117`**
  - *Phase 18 (`US-19`):* Timekontrol for butikschef, tillægsberegning (`+29`/`+52`/`+58 kr./t`), låst godkendelse og `salary.dk` UTF-8 BOM CSV-eksport + tests.
- [X] **Batch 22 — `/speckit-implement T134-T135`**
  - *MVP-gate (Wave 1C Checkpoint):* OpenAPI 3.0.3-kontrakttest (`test_openapi_sync.py`) og komplet `401`/`403`/GDPR/`503`-sikkerhedssuite (`test_rbac_gdpr_revocation.py`).

---

## Del 5: Wave 2 — Skabeloner, budget & fraværskalender (Should Have)

- [X] **Batch 23 — `/speckit-implement T118-T123`**
  - *Phase 19 (`US-08`):* 1/2/4-ugers vagtskabeloner (`merge`/`replace`), live normtimer og estimeret lønbudget inkl. tillæg + tests.
- [X] **Batch 24 — `/speckit-implement T124-T127`**
  - *Phase 20 (`US-09`):* Samlet fraværskalender med nøglebærer-overlap, feriegodkendelse og konfliktbekræftelse mod planlagte vagter + tests.

---

## Del 6: Wave 3 & Afslutning — Vagttjeklister, dokumentation & eksamen (Could Have)

- [X] **Batch 25 — `/speckit-implement T128-T133`**
  - *Phase 21 (`US-17`):* Chef-redigering af tjeklisteskabeloner, vagttjeklister med afkrydsning og overleveringsnoter mellem vagter + tests.
- [X] **Batch 26 — `/speckit-implement T136-T140`**
  - *Phase 22 (Polish & eksamensleverancer):* `README.md`, `CONTRIBUTE.md`, dansk UI/WCAG/performance-audit, fuld `quickstart.md` E2E-validering (inkl. genkørsel af `T134`–`T135`), opdatering af `docs/prompt-log.md` og afsluttende `/speckit-converge`-rapport (`docs/converge-report.md`).

---

## Del 7: Brugerfund & Auto-planlægger (Efterprøvning & Udvidelse)

- [X] **Batch 27 — `/speckit-implement T141-T145`**
  - *Phase 23 (Alle 5 fund):* Genaktivér/slet/frigiv e-mail på deaktiverede medarbejdere + påkrævet kompetence, chef-notifikation & godkendelse af al utilgængelighed, regel om min. 2 på vagt + vagttype-tidsvindue + konkret regelårsag i fejltekster, personlige medarbejder-indstillinger inkl. Lyst/Mørkt tema, samt chat ulæst-badge og synk af notifikationsklokken + tests.
- [X] **Batch 28 — `/speckit-implement T149-T153`**
  - *Phase 25 (Runde 2 fejlrettelser & UX-polering):* Fix chat-flimmer/skeleton-loop, fjern side-autoscroll og tilføj besked-preview i trådliste; fix mørkt tema-kontrast på klokke/vagtplan/sygeknapper/chat; blokér ukvalificerede bud på ledige vagter, send notifikation ved ny ledig vagt og tydeliggør afviste vagtbytter; stram *Åbnevagt* (`<= 10:00` / `09:45` default) + *Gå til godkendelse*-knap på Utilgængelighed for chef + tests.
- [X] **Batch 29 — `/speckit-implement T154-T159`**
  - *Phase 26 (Runde 3 fejlrettelser, badges & 8 medarbejdere):* Tillad vagtbytte af åbnevagt med ikke-nøglebærer når 2. nøglebærer dækker, weekend-lukkevagt tider, fjern normtimer/lønbudget fra Vagtplanlægger, tydelig afvisning/dobbeltbooking; chat-læsekvitteringer (*Leveret*/*Læst*); røde handlings-badges i menuen (Opslag, Bytte, Fravær, Vagter, Lønkontrol); Fraværskalender farver/mørkt tema; låst kritiske vagtnotifikationer + stempel-ind kun på dagens vagt + 1 chef & 8 medarbejdere (`2×37t`, `2×20t`, `3×15t`, `1×12t`) i seed + tests.
- [X] **Batch 30 — `/speckit-implement T146-T148`**
  - *Phase 24 (`FR-033` Auto-planlægger):* Deterministisk auto-udfyldning af lovlig vagtplankladde (*"Auto-udfyld kladde"*-knap i *Vagtplanlægger*, `POST /api/v1/schedules/{schedule_id}/auto-fill` og fuldtids weekendfordeling ca. hver 3. weekend + integrationstests).
- [X] **Batch 31 — `/speckit-implement T160-T166`**
  - *Phase 27 (Runde 4 fejlrettelser, arbejdsgange & december-seed):* Gør *Fraværskalender* til ren læseoversigt og flyt godkendelse + rød handlings-badge til *Utilgængelighed*; flyt *"Normtimer og estimeret lønbudget"* nederst i *Lønkontrol & eksport*; auto-frigiv sygemeldt vagt med det samme ved godkendelse; vis rød (error) toast når ingen kolleger kan tage en frigivet sygevagt; tilføj *"Markér alt som læst"* i notifikationsklokken (`POST /api/v1/notifications/read-all`); samt udfyld hele december måned i `seed.py` + tests.
- [X] **Batch 32 — `/speckit-implement T167-T169`**
  - *Phase 28 (Runde 5 fejlrettelser — Chef-ekskludering & fuld december CSV-prototype):* Ekskludér *Butikschef* fra lønkontrol/normtimer og som standard-gulvmedarbejder i vagtplanlægning/auto-planlægger; sørg for at prototypens december-eksport til `salary.dk` CSV viser alle 8 gulvmedarbejdere med vagter i december som et realistisk eksempel (uden at ændre `FR-032`-reglen) + tests.
- [X] **Batch 33 — `/speckit-implement T170-T172`**
  - *Phase 29 (Runde 6 fejlrettelser — Mobil Web Push & 11-timers regel på samme dag):* Fejlfind og fiks mobil W3C Web Push-levering (VAPID `mailto:`-subject, stale subscription-fornyelse ved VAPID-nøgleskift, fejlvisning + *"Send test-notifikation"*-knap); justér `REST_11H` i `labour_law.py` så ikke-overlappende vagter samme dag (f.eks. `10:00–14:30` + `14:30–19:00`) ikke fejlagtigt blokeres som 0,0 timers hvile, mens 11-timers hvile mellem arbejdsdage bevares + tests.
- [X] **Batch 34 — `/speckit-implement T173-T175`**
  - *Phase 30 (Runde 7 fejlrettelser — Sammenhængende vagter i Teamoversigt & Push-abonnement pr. bruger):* Slå tilstødende samme-dags vagter for samme medarbejder visuelt sammen til én linje i *Vagtoversigt* (tidl. *Teamoversigt*, f.eks. `10:00–19:00`, mens DB-rækker bevares separat); bind/fjern Web Push-abonnement automatisk ved log ind / log ud / brugerskift (`DELETE /api/v1/notifications/push-subscriptions` + auto-rebind), så tidligere brugers chef-notifikationer aldrig pushes til ny bruger på samme enhed + tests.
- [X] **Batch 35 — `/speckit-implement T176-T182`**
  - *Phase 31 (Fund fra Tænke-højt-test — Navngivning, slanket forside m. direkte stempel, udvidet Vagtoversigt, datogrupperet Lønkontrol & december-seed):* Omdøb *"Utilgængelighed"* → **"Fraværsanmodning"**, *"Teamoversigt"* → **"Vagtoversigt"**, og *"Vagt- og teamchat"* → **"Chat"** (behold *"Timer"* i bundbaren); sæt standardfane i *Ledige vagter & bytte* til *"Nyt bytte"* for medarbejdere og tilføj ~1,5s animeret beregnings-loading på *"Auto-udfyld kladde"*; slank *"Min vagtplan"* til aflange vagtbokse (dato, tid, vagttype, pause, kompakt tjekliste) med tydelig nuance-farvet *"Stempel ind"*/*"Stempel ud"*/færdig-status til højre på dagens vagt og klik på vagtboksen til vagten i *Vagtoversigt*; gør *Vagtoversigt* til medarbejderens standard *"Kun mine vagter"* (med kollega-/teamfilter) og klikbar vagtdetalje-modal inkl. kolleger, pause, tjekliste, vagtchat, *"Byt vagt"* & *"Meld syg"* (med iOS `safe-area`-sikret dialog); forenkl *Lønkontrol & eksport* (start på *"Kræver kontrol"*, datogrupperet visning, ingen *"Godkend"*-knap på auto-godkendte poster, fold-ud lønbudget nederst); tilføj IME-sikker *Enter to submit* på login/adgangskodeskift; samt seed realistiske december-tidsregistreringer for alle 8 medarbejdere i `seed.py` + opdatér spec/docs/tests.
