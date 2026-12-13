# Projektresumé & Den Røde Tråd — BodyShift (*The Body Shop – Frederiksberg Centret*)

> **Formål:** Dette dokument samler det fulde overblik over hele 3. semester eksamensprojektet (**BodyShift**) med fokus på **den røde tråd** fra virksomhedsproblem og empiri → **Forretningsdesign og analytics** → **Systemudvikling** (Brugerrejser, User Stories, GitHub Spec Kit & brugerafprøvning) → **Softwarearkitektur og IT-infrastruktur** (3-lags arkitektur, PostgreSQL SSOT, Docker, REST/OpenAPI, sikkerhed & AI-ejerskab). Dokumentet er bygget direkte på projektets artefakter i `context/`, `.specify/`, `specs/001-bodyshift-mvp/`, `docs/` og den implementerede kildekode.

---

## 1. Eksamensramme, Case & Kerneproblem

### 1.1 Eksamenskrav (`context/teacher/ITAR 3. semester eksamensopgave F26.pdf`)
- **Overordnet mål:** Hjælpe en selvvalgt organisation med at blive mere **datadrevet og effektiv gennem digitale løsninger**, med fokus på **interne processer** og snitflader til eksisterende systemer.
- **Målgruppekrav:** Løsningen skal tilgodese **mindst to interne målgrupper**.
- **Rapport & Aflevering:** Aflevering i Wiseflow **16/12 kl. 12:00**; maksimalt **30 normalsider** (à 2.400 anslag) ekskl. forside, indholdsfortegnelse, litteraturliste, referencer og bilag; **Harvard-referencestandard** i parentesform; link til GitHub-repository på forsiden; udvalgte nøgleprompts i rapporten; kildekode + Docker Compose + GitHub Spec Kit-filer på GitHub.

### 1.2 Organisationen & Den Empiriske Case (`TM1`, `R-01`)
- **Virksomhed:** **The Body Shop – Frederiksberg Centret**, en selvstændig detailbutik ejet af **Anna Jacobsen**, som har købt butikken ud af kæden. Butikken køber fortsat varer fra The Body Shops hovedlager, men drives selvstændigt.
- **Særlig driftskontekst:** Anna bor på **Færøerne** og styrer en stor del af administrationen på afstand, mens gulvpersonalet (i systemets aktuelle opsætning 8 medarbejdere på 18+ år: 2 fuldtid på 37t, 2 deltid på 20t, 3 deltid på 15t og 1 deltid på 12t) arbejder fysisk i butikken.
- **Empirisk grundlag (`Fase 1 - Research.png`):**
  1. **Informantforespørgsel (desk research):** Samtale med **Jasmina** (ansat i butikken i Frederiksberg Centret), som afdækkede den daglige brug af fysisk papirkalender og privat WhatsApp-gruppe.
  2. **Observation 1 (Udeblivelse fra vagt):** En medarbejder udeblev fra en vagt, fordi en vagtplanændring aftalt i WhatsApp druknede i generelle beskeder, mens et forældet smartphone-billede af papirkalenderen stadig cirkulerede.
  3. **Observation 2 (Manglende løn for ekstravagt):** Ekstravagter aftalt i WhatsApp blev aldrig skrevet ind i hånden på papirkalenderen i baglokalet (eller skriften var ulæselig ved månedsskifte), hvilket gav fejl og manglende udbetaling i `salary.dk`.

### 1.3 De to interne målgrupper (og validerede Personaer)
1. **Butikschef (`BUTIKSCHEF`) — Persona: *Anna Jacobsen* (52 år, eneejer på Færøerne):**
   - Skal kunne planlægge, validere lovkrav, godkende vagtbytter/fravær/sygdom, udsende driftsopslag samt kontrollere og eksportere løngrundlag **uafhængigt af fysisk lokation**.
2. **Butiksmedarbejder (`BUTIKSMEDARBEJDER`) — Persona: *Freja Lindholm* (22 år, CBS-studerende på deltid):**
   - Har brug for en **mobil-først** løsning med altid opdateret vagtplan, privat kalendersynk, gnidningsfrie vagtbytter, adskillelse af arbejde og privatliv (ingen private telefonnumre i WhatsApp + fritidsro) samt sikker tidsregistrering.

---

## 2. Den Røde Tråd på tværs af alle 3 fagområder

Projektets stærkeste eksamensargument er, at **intet teknisk valg er grebet ud af luften**. Hvert arkitektur-, data- og UI-valg i *Softwarearkitektur og IT-infrastruktur* udspringer direkte af behov opdaget i *Systemudvikling*, som igen udspringer af dokumenteret spild, rodårsager og lovkrav fra *Forretningsdesign og analytics*.

```mermaid
flowchart TB
    Emp["Empiri & Case<br/>Jasmina (FRB Centret) · Anna (Færøerne)<br/>Obs. 1: Udeblevet vagt · Obs. 2: Glemt løn"]
    --> FD["1. FORRETNINGSDESIGN & ANALYTICS (4-faset tragt)<br/>BMC AS-IS + BME + Scope<br/>→ SIPOC + BPMN AS-IS + 5 Why's (Rodårsag: Manglende SSOT)<br/>→ SWOT/Matricer/TOWS + Digital Modenhed (Gen 1→2) + GAP<br/>→ 2× VPC + BPMN TO-BE + BMC TO-BE"]

    FD -->|"Pains, Gaps & TO-BE flows"| SU["2. SYSTEMUDVIKLING<br/>Brugerrejse (Freja & Anna) → 4 Pain-klynger<br/>→ 19 danske User Stories (US-01..US-19) + MoSCoW + FURPS+<br/>→ GitHub Spec Kit: Constitution → Specify → Clarify<br/>→ Plan → Tasks → Implement → Converge<br/>→ 19 UI-designprincipper + 7 fejlrettelsesrunder + Tænke-højt-test"]

    SU -->|"Spec Kit (spec, plan, tasks, OpenAPI)"| SWA["3. SOFTWAREARKITEKTUR & IT-INFRASTRUKTUR<br/>3-lags backend (presentation → business → data) + AST-test<br/>PostgreSQL 17 SSOT (31 tabeller) + Docker Compose (4 containere)<br/>Nginx (:8080) + OpenAPI 3.0.3 / Swagger UI (:8081)<br/>HttpOnly sessions (401 vs. 403 RBAC) + GDPR (0 tlf.nr.)<br/>9-regel lov- & kompetencemotor + WebSocket + Web Push + .ics + salary.dk CSV"]
```

### Sporbarhedstabel fra Problem til Kode (Eksempler på Den Røde Tråd)

| Empirisk problem / Pain | Forretningsdesign & Analytics | Systemudvikling (Brugerrejse / Spec Kit) | Softwarearkitektur & Kode |
|---|---|---|---|
| **Forældet foto af papirplan & glemte WhatsApp-ændringer** (*Obs. 1*) | **5 Why's:** Manglende *Single Source of Truth* (SSOT); **BPMN AS-IS** spild: dobbeltarbejde & ventetid; **GAP-analyse:** Siloarkitektur (Gen 1). | **Brugerrejse:** *Moment of Truth* (udeblivelse); **US-04, US-06, US-07** (*Kladde vs. Udgivet*, kalendersynk); **FR-009, FR-013–FR-015**. | **PostgreSQL 17 SSOT** (`schedules`, `shifts`, `shift_assignment_tombstones`); **Nginx + React PWA**; realtids **WebSocket** `schedule.published`/`shift.updated`; **RFC 5545 `.ics` feed** med `SEQUENCE` & `STATUS:CANCELLED`. |
| **Anna på Færøerne afhængig af fysisk papir i København** | **BMC AS-IS/TO-BE:** Frigøre ejers tid fra manuel proxy-styring; **TOWS (`S2+O1+O2`)**. | **Persona 2 & Brugerrejse (Chefen):** Fjernstyring af kladde & 1-kliks godkendelse; **US-04, US-06, US-11**. | **Containeriseret webapplikation** (`frontend` + `backend` + `db`), remote HTTPS-adgang, **EU/EEA Cloud** hostinganbefaling (`R-10`). |
| **Ulovlige vagtkombinationer & manglende nøglebærere** | **BME:** Arbejdstidslov (11t, fridøgn, 48t/4 mdr., pause) + kompetencekrav; **TOWS (`W1+W2+T1+T3`)**. | **Pain-klynge:** *Lovkrav & Kompetencekontrol*; **US-05, US-10, US-11, US-13**; **OQ-1** & **FR-011–FR-012**. | **Layer 2 Business Engine** (`business/rules/labour_law.py`, `competencies.py`, `danish_holidays.py`, `engine.py`) + uforanderlig audit-log (`compliance_overrides`) og `shift_change_confirmations`. |
| **Private telefonnumre i WhatsApp & fratrådte beholder adgang** | **BME & SWOT (`W1`, `T1`):** GDPR-risiko og udvisket grænse mellem arbejde og fritid. | **US-01, US-02, US-14, US-15, US-16** (*opprioriteret til Must Have* efter VPC-tjek); **FR-003–FR-005, FR-024–FR-027**. | Ingen telefonnummer-kolonne i `employees`; **PostgreSQL-sessions** i `HttpOnly`-cookies (valgt frem for stateless JWT i `R-05`); `401` vs. `403` RBAC; `< 1s` deaktiverings-lukning (HTTP, WS `4401`, `.ics` `404`); server-side `quiet_on_days_off` Web Push. |
| **Glemte ekstravagter & manuel tastning i `salary.dk`** (*Obs. 2*) | **BME:** Tidsregistreringslov (1. juli 2024); **BPMN Fase 3 AS-IS → TO-BE**; **SCOPE:** Integrer via CSV, bevar `salary.dk`. | **Brugerrejse:** *Moment of Truth* ved månedsskifte; **US-18, US-19**; **OQ-3** & **FR-029–FR-032**. | `time_entries` (`uq_time_entries_single_open_clockin` forhindrer dobbelt stempel-ind) + `time_entry_audit_logs`; **Layer 2 `salary_csv.py`** med tillægsberegning (`+29`/`+52`/`+58 kr./t`), UTF-8 BOM `;`/`,` CSV, `409`-blokering & fastfrosset `payroll_exports`-snapshot. |

---

## 3. Fag 1: Forretningsdesign og Analytics

### 3.1 Valg af Emneområder & Metode (`T1`, `T3`)
Ifølge eksamensopgaven skal mindst **to af tre emneområder** inddrages. Gruppen har bevidst valgt:
1. **Emneområde 1: Forretningsudvikling og innovation** (`BMC AS-IS`, `BME`, `SWOT` + `Prioriterings-/Muligheds-/Trusselmatrix` → `TOWS`, `VPC`, `BMC TO-BE`).
2. **Emneområde 2: Forretningsprocesser og optimering** (`Scope`, `SIPOC`, `BPMN AS-IS`, `5 Why's`, `Digital Modenhed`, `GAP-analyse`, `BPMN TO-BE`).
- **Bevidst fravalg af Emneområde 3 (Tableau-dashboard):** Dokumenteret i `.specify/memory/constitution.md` (*Mandatory Scope*) og `Analyse og procesrækkefølge.md` for at sikre dybde og pladsøkonomi inden for grænsen på 30 normalsider, mens datadrevet drift stadig adresseres direkte gennem strukturerede vagt-, fraværs-, lønbudget- og tidsregistreringsdata.

### 3.2 Den 4-Fasede Analyse-Tragt (`context/teacher/Analyse og procesrækkefølge.md` + `context/teacher/images/`)

| Fase | Analyser & Artefakter | Centrale Indsigter der driver projektet videre |
|---|---|---|
| **1. Overblik & Afgrænsning (Makro AS-IS)** | **1. BMC (AS-IS v1.0)**<br>**2. BME (Omverden)**<br>**3. Scope (`SCOPE.png`)** | • *BMC AS-IS:* Værditilbuddet afhænger af faglig hudplejerådgivning på gulvet, men *Key Activities* tynges af manuel papirplanlægning, WhatsApp-koordinering og dobbeltindtastning i `salary.dk`.<br>• *BME:* Eksterne lovkrav tvinger forandring igennem — **11-timers hvile, ugentligt fridøgn, 48-timers gennemsnit, pauser >= 6t, tidsregistreringsloven (1. juli 2024), GDPR** samt detailhandlens **spidsbelastninger** (weekender, udsalg, jul).<br>• *Scope:* Skarpt snit: Vagtplan, regelkontrol, vagtbytte/sygdom, kontekstchat, driftsopslag, privat kalendersynk og tidsregistrering/CSV er **inden for scope**; selve lønudbetaling/SKAT/pension i `salary.dk`, POS/kassesystem, webshop og fysisk vareflow er **uden for scope**. |
| **2. Proceskortlægning & Diagnose (Mikro AS-IS)** | **4. SIPOC (`SIPOC.png`)**<br>**5. BPMN AS-IS (`fase-1` til `fase-3`)**<br>**6. 5 Why's (`5 Why's.png`)** | • *SIPOC:* Kortlægger 3 sammenhængende delprocesser (*Vagtplan*, *Vagtbytte/sygdom/drift*, *Tidsregistrering/løn*) og klassificerer aktiviteter i *Value Added*, *Necessary Non-Value Added* og ren *Non-Value Added* (manuelt lovtjek, dobbeltarbejde på papir/WhatsApp, manuel optælling til `salary.dk`).<br>• *BPMN AS-IS:* 3 diagrammer med tydelige lanes (*Butikschef*, *Butiksmedarbejder*, *Kollega*) samt eksterne pools (*WhatsApp* og `salary.dk`) dokumenterer ventetid, druknede tråde og synkroniseringsfejl.<br>• *5 Why's (3 spor):* Graver fra symptomerne ned til de tre egentlige **rodårsager**: (1) manglende fælles digital `SSOT`, (2) fravær af samlet arbejdsflow mellem plan, kompetencer og kommunikation, og (3) papirbaseret tidsregistrering uden kobling til `salary.dk`. |
| **3. Strategisk Vurdering & Modenhed** | **7. SWOT + 3 Matricer → TOWS**<br>**8. Digital Modenhed & GAP** | • *SWOT & Matricer:* Vægter *Styrker* (*S1* faglig rådgivning, *S2* kort beslutningsvej hos eneejer, *S3* fleksibelt team), *Svagheder* (*W1* ingen SSOT, *W2* tavs regelviden, *W3* manuel timeregistrering), *Muligheder* (*O1* modne vagtsystemer, *O2* høj digital modenhed hos unge medarbejdere, *O3* spidsbelastningssalg) og *Trusler* (*T1* lovkrav/bøder, *T2* kundeflugt ved ventetid, *T3* sygdom/spidsbelastning).<br>• *TOWS:* Udleder konkrete løsningsgreb (`W1+O1+O2`: erstat papir/WhatsApp med én mobilplatform; `W1+W2+T1+T3`: realtidskontrol af lov & kompetencer; `W3+T1`: digital tidsregistrering & CSV-eksport).<br>• *Digital Modenhed:* Løfter butikken fra **under Generation 1** (siloarkitektur med papir/WhatsApp) til **Generation 2** (standardiseret 3-lags Enterprise-kerneplatform med SSOT), mens **Generation 3–4** (fuld API-integration til POS og `salary.dk`) placeres som realistisk næste skridt i `GAP-analysen`. |
| **4. Fremtidigt Design (TO-BE)** | **9. 2× VPC**<br>**10. BPMN TO-BE (`fase-1` til `fase-3`)**<br>**11. BMC TO-BE (v2.0)** | • *VPC (interne kunder):* Kortlægger Jobs, Pains og Gains for både **Butikschef** (fjernstyring, lovsikkerhed, lønbudget) og **Butiksmedarbejdere** (overblik, hurtige bytter, fritidsro, korrekt løn) og oversætter dem til konkrete *Pain Relievers* og *Gain Creators*.<br>• *BPMN TO-BE:* Indfører en ny intern lane: **Vagtplansystem (SSOT & Regelmotor)** og rene eksterne grænseflader (*Privat kalender Apple/Google* og *salary.dk*), så WhatsApp-poolen forsvinder 100 %.<br>• *BMC TO-BE:* Viser den forretningsmæssige effekt: frigjort ledelsestid til salg/rådgivning, lavere omkostninger ift. dyre licenstunge HR-systemer, bedre match mellem lønprocent og spidsbelastninger samt minimeret risiko for lovbrud og bøder. |

---

## 4. Fag 2: Systemudvikling — Brugerrejse, User Stories & GitHub Spec Kit

### 4.1 Brugerrejse (Fase 0–4) & Validerede Personaer (`context/teacher/images/Brugerrejse/`, `brugerrejser-eksamensguide.md`)
Gruppen anvendte den udvidede 6-fase model fra undervisningen:
- **Fase 0a & 0b (Scope & Lean Personaer):** Afgrænser problemet til manglende `SSOT` ved opdatering af papirvagtplan gennem WhatsApp og opstiller to personahypoteser valideret gennem informantdata fra butikken.
- **Fase 1 (Research):** Triangulerer desk research via *Jasmina* med de to dokumenterede driftsobservationer (*Obs. 1* & *Obs. 2*).
- **Fase 2 (Kortlægning på tidslinje):** To komplette brugerrejser (**Freja Lindholm** over ønskeperiode → uge → månedsskifte, og **Anna Jacobsen** fra Færøerne → vagtudarbejdelse → godkendelser → `salary.dk`-indtastning) med farvekodede *Touchpoints*, *Pains*, *Gains* og kritiske **Moments of Truth** (udeblivelse pga. gammelt foto; glemt ekstravagt på lønseddel; manuelle tastefejl ved månedsskifte).
- **Fase 3 (Analyse via Affinity-gruppering):** Samler samtlige pains i **4 tværgående klynger**:
  1. *Vagtplan & Fjernstyring*
  2. *Kommunikation & Vagtbytte*
  3. *Lovkrav & Kompetencekontrol*
  4. *Tidsregistrering & Løngrundlag*

### 4.2 Fra Brugerrejse & VPC til 19 User Stories (`context/team/User Story.md`)
De 4 Pain-klynger og begge VPC'er blev transformeret direkte til **5 Epics (`E1`–`E5`)** og **19 danske User Stories (`US-01`–`US-19`)** i INVEST-format med testbare *Given/When/Then* acceptkriterier (*Givet … når … så …*) og 100 % verificeret sporbarhed til samtlige koder i medarbejder- og chef-VPC'en:
- **Wave 1A (`Must Have`, 7 stories):** `US-01`–`US-02` (Adgang, GDPR-profiler, deaktivering) + `US-03`–`US-07` (Utilgængelighed, kladdeplanlægning, lov- & kompetencemotor [7 grundregler, udvidet til 9 i Batch 27] + nød-override, SSOT-udgivelse, mobil *"Min vagtplan"* & `.ics`-kalendersynk). *Milepæl: Papirvagtplanen erstattes.*
- **Wave 1B (`Must Have`, 7 stories):** `US-10`–`US-13` (Forhåndsvaliderede vagtbytter, 1-kliks godkendelse, akut sygdom & frigivelse) + `US-14`–`US-16` (Kontekstbaseret vagtchat med *"Overtag"*, opslagstavle med læsekvitteringer, 1-til-1/gruppechat, fritidsro & Web Push). *Milepæl: Privat WhatsApp pensioneres 100 %.*
- **Wave 1C (`Must Have`, 2 stories):** `US-18`–`US-19` (Aktiv stempling ind/ud, afvigelser, timekontrol med tillæg & `salary.dk` CSV-eksport). *Milepæl: Produktionsklar MVP.*
- **Wave 2 (`Should Have`, 2 stories):** `US-08`–`US-09` (1/2/4-ugers vagtskabeloner, normtimer/lønbudget, samlet fraværskalender).
- **Wave 3 (`Could Have`, 1 story):** `US-17` (Vagttjeklister & overleveringsnoter mellem vagter).
- **Tværgående kvalitetskrav:** Defineret i *FURPS+ / Definition of Done* (Sikkerhed/GDPR/RBAC, Dataintegritet/SSOT, Ydeevne `< 2s` / `< 3s`, Brugervenlighed mobil+desktop, Supportability med Docker & OpenAPI).

### 4.3 GitHub Spec Kit Livscyklus & Kontinuerlig Synkronisering (`T1`)
Hele applikationen er udviklet gennem **GitHub Spec Kit** i `.specify/` og `specs/001-bodyshift-mvp/`:

1. **`Constitution` (`.specify/memory/constitution.md` v1.3.0):**
   - Etablerer 10 bindende principper (`I`–`X`) med eksplicit kildehenvisning til lærerkrav (`T1`, `T2`, `T3`) og teamaftaler (`TM1`–`TM3`, `TD`), samt 5 åbne spørgsmål (`OQ-1`–`OQ-5`). Lærerkrav har altid forrang.
   - Fastlægger tosproget grænseflade (Princip II): Dansk brugerflade, danske User Stories og danske fejl-/CSV-tekster; engelsk kode, OpenAPI-beskrivelser og teknisk specifikation.
2. **`Specify` (`specs/001-bodyshift-mvp/spec.md`):**
   - Omsætter alle 19 User Stories til 32 oprindelige + 1 senere tilføjet (`FR-033`) funktionelle krav (`FR-001`–`FR-033`), edge cases og 8 målbare succeskriterier (`SC-001`–`SC-008`). Kvalitetstjekket i `checklists/requirements.md` (`16/16`).
3. **`Clarify` (`spec.md › Clarifications` & `checklists/pre-implement.md`):**
   - Lukker `OQ-1`–`OQ-3` (17-ugers rullende gennemsnit, `>= 6t` pauseregel, åbne-/lukketider, helligdage ekskl. *Store Bededag*, `salary.dk` CSV-format og `±5 min` auto-godkendelse, engangsadgangskode).
   - Alle 38 præ-implementeringstjek (`CHK001`–`CHK038`) blev gennemgået interaktivt før kodning (f.eks. normaltimer-først pausefradrag, fastfrosset `csv_content`-snapshot og obligatorisk chef-godkendelse af akut sygdom med 15-min fortrydelse).
4. **`Plan` (`plan.md`, `research.md`, `data-model.md`, `contracts/`, `quickstart.md`):**
   - Fastlægger 3-lags Python-arkitekturen, 31 PostgreSQL-tabeller, den kanoniske OpenAPI `3.0.3` kontrakt (`62` paths / `82` operationer), WebSocket/Web Push/`.ics`/CSV-protokoller, alle 10 arkitekturbeslutninger (`R-01`–`R-10`) og opdelingen af Wave 1 i sub-waves `1A`, `1B` og `1C`.
5. **`Tasks` (`tasks.md` & `context/team/implementerings-batches.md`):**
   - Nedbryder arbejdet i afhængighedsstyrede, testbare tasks organiseret i overskuelige implementerings-batches (`Batch 1`–`35`, i alt **182 tasks `T001`–`T182`**), hvor teamet før hvert commit godkendte agentens opsummering af ændringerne op mod automatiserede testresultater og løbende manuel afprøvning i browser/på mobil (Princip X).
6. **`Implement` & Iterativ Brugervalidering (`Batch 1`–`35`):**
   - **Batches 1–26 (`T001`–`T140`):** Implementerer hele Wave 1A, 1B, 1C, 2, 3 samt Phase 22 (inkl. teamets **19 UI-designprincipper** fra `context/team/ui-designprincipper/designprincipper.md`: OKLCH-farveskala, `tabular-nums`, kerning/leading, `safe-area` til iPhone notch, `>= 44×44 px` touch targets, IME-sikker `Enter` to submit, Jakob's Law, Gestalt-gruppering og `< 300ms` afbrydelige animationer).
   - **Batches 27–34 (`T141`–`T175`):** Efter grundig gennemtestning i browser og på mobil indsamlede teamet konkrete fejl og UX-forbedringer i `context/team/mistakes/noter_til_vores_system_der_skal_rettes_op_på.md` (alle 97 linjer løst og afkrydset `[X]`):
     - *Batch 27 (`T141`–`T145`):* Genaktivering/sletning af deaktiverede medarbejdere + påkrævet kompetence, chef-godkendelse af al utilgængelighed, `MIN_STAFFING_2` (min. 2 på vagt), `SHIFT_TYPE_HOURS`, konkret regeltekst i fejl, personlige indstillinger m. Lyst/Mørkt tema, samt chat ulæst-badge & notifikationssynk.
     - *Batch 28 (`T149`–`T153`):* Chat-flimmer/autoscroll/besked-preview, mørkt tema-kontrast, blokering af ukvalificerede bud på ledige vagter, tydelige afviste bytter & stramning af *Åbnevagt* (`<= 10:00` / `09:45` default).
     - *Batch 29 (`T154`–`T159`):* Tilladt vagtbytte af åbnevagt når 2. nøglebærer dækker, weekend-lukketider, chat-læsekvitteringer (*Leveret*/*Læst*), røde handlings-badges i navigationen, låste kritiske vagtnotifikationer, stempel-ind bundet til dagens vagt, og fuld butiksbesætning i seed (`1 chef + 8 medarbejdere`).
     - *Batch 30 (`T146`–`T148`, `FR-033`):* Deterministisk **Auto-planlægger** (*"Auto-udfyld kladde"*) med fuldtids weekendrotation ca. hver 3. weekend.
     - *Batch 31 (`T160`–`T166`):* Ren læseoversigt i *Fraværskalender* + godkendelser/badge flyttet til *Utilgængelighed*, flyttet lønbudget nederst i *Lønkontrol*, øjeblikkelig auto-frigivelse ved godkendt sygemelding, rød fejl-toast ved 0 kvalificerede kolleger, *"Markér alt som læst"* i klokken, og fuld december-vagtplan i `seed.py`.
     - *Batch 32 (`T167`–`T169`):* Ekskludering af *Butikschef* fra lønkontrol/normtimer og standard gulvbemanding + fuld december `salary.dk` CSV-eksempel.
     - *Batch 33 (`T170`–`T172`):* Fuld mobil W3C Web Push-fejlfinding (`mailto:` VAPID-subject, stale subscription-fornyelse, *"Send test-notifikation"*) + justering af `REST_11H` for ikke-overlappende samme-dags vagter (f.eks. `10:00–14:30` + `14:30–19:00`).
     - *Batch 34 (`T173`–`T175`):* Visuel sammenlægning af tilstødende samme-dags vagter i *Vagtoversigt* (tidl. *Teamoversigt*) + automatisk binding/afmelding af enhedens Web Push-abonnement ved log ud og brugerskift.
   - **Tænke-højt-test & Batch 35 (`T176`–`T182`):** Der blev udarbejdet et neutralt manuskript (`context/team/Brugertest/taenke-hoejt-test-manuskript.md`), gennemført brugertest med konkrete resultater (`context/team/Brugertest/brugertest-resultater.md`), og feedbacken blev omsat til **Batch 35 (`T176`–`T182`)**: omdøbning til mere intuitive menunavne (*Fraværsanmodning*, *Vagtoversigt*, *Chat*), standardfane *"Nyt bytte"*, slanket *"Min vagtplan"* med direkte stempel-knap på dagens vagt, klikbare vagtdetaljer i *Vagtoversigt*, datogrupperet *Lønkontrol* (*Kræver kontrol* øverst), *Enter to submit* på login samt fulde december-tidsregistreringer for alle 8 gulvmedarbejdere i `seed.py`.
   - **Kravsynkronisering på tværs af niveauer (`T1`):** Ændringer fra fejl- og brugertestrunderne er opdateret synkront i `spec.md`, `plan.md`, `tasks.md`, `implementerings-batches.md`, `contracts/openapi.yaml`, backend, frontend og tests.
7. **`Converge` (`docs/converge-report.md`):**
   - Verificerer **100 % paritet (`182 / 182 tasks`, `0` åbne huller)** mellem constitution, spec, plan, kontrakt, tests og kode pr. `2026-12-04`.

---

## 5. Fag 3: Softwarearkitektur og IT-infrastruktur (De 10 Fokusområder `T2 › 1–10`)

### Focus 1 — Virksomhedens nuværende arkitektur (`decisions`, `boundaries`, `conventions`)
- **Decisions:** Ad-hoc nul-licens værktøjer (papirvagtplan i baglokalet + privat WhatsApp + `salary.dk`), hvor arbejdsretlige regler og kompetencekrav kun eksisterer som tavs viden hos Anna på Færøerne, og lokale ansatte agerer manuel proxy for papirrettelser og fotos.
- **Boundaries:** (1) *The Body Shop hovedlager & fysiske betalingsterminaler (POS)* — forbliver uændrede og uden for systemets scope, berøres kun indirekte via `Vareopfyldning`-vagter og kampagneopslag; (2) *Privat WhatsApp Cloud* — afskaffes og erstattes 100 % af BodyShift; (3) *`salary.dk` & ekstern bogholder* — bevares bag en ren CSV-filgrænseflade.
- **Conventions:** Månedlige lønperioder (`1.–sidste dag i måneden`), min. 4 ugers planlægningshorisont, voksne medarbejdere (18+) på fuldtid (37t) eller deltid, 3 kompetencemærkater (*Åbne-/lukkeansvarlig*, *Erfaren*, *Nyansat*), 4 vagttyper (*Åbnevagt*, *Mellemvagt*, *Lukkevagt*, *Vareopfyldning*), fjernadgang fra Færøerne og BYOD-smartphones uden deling af private telefonnumre.

### Focus 2 — Kvalitetsattributter & "Klar til produktion"
- **Top 3 prioriterede kvalitetsattributter:**
  1. **Sikkerhed & GDPR-privatliv:** `401` vs. `403` RBAC, `HttpOnly` sessions, `Argon2id` hashing, 0 eksponerede telefonnumre/lønninger/sygenoter, `< 1s` adgangsspærring ved deaktivering, 0 secrets i Git.
  2. **Dataintegritet & Lovoverholdelse:** Én relationel PostgreSQL `SSOT`, server-side 9-regel motor (7 lov-/kompetenceregler + 2 butiksregler), `SELECT ... FOR UPDATE` mod race conditions, uforanderlige audit-logs (`compliance_overrides`, `time_entry_audit_logs`, `payroll_exports`).
  3. **Ydeevne & Mobil-først brugervenlighed:** Vagtplan, regelkontrol og chat svarer på **`< 2,0 sek.`** (`SC-001`); `salary.dk` CSV-eksport på **`< 3,0 sek.`** (`SC-002`); responsiv React PWA ned til `375 px` uden vandret scroll + `>= 44×44 px` trykflader.
- **Bevidst fravalgt i MVP:** Multi-butik multi-tenancy og horisontal multi-node clustering (unødig kompleksitet for én enkelt butik med ~9 ansatte).
- **Dokumentation af produktionsparathed:** Omfattende automatiseret testdækning (`backend/tests/{architecture,unit,contract,integration,security}` + `frontend/tests/batch27..35` + `foundation.test.mjs`), streng OpenAPI-kontraktparitet og `503` DB-nedbrudshåndtering.

### Focus 3 — Arkitekturdiagram & End-to-End Request Trace

```mermaid
flowchart TB
    subgraph Clients["Eksterne Klienter & Virksomhedsgrænser"]
        EmpMobile["Butiksmedarbejder Smartphone<br/>(React/TS/Tailwind PWA + Service Worker)"]
        MgrDesktop["Butikschef Desktop (Færøerne / Butik)<br/>(Browser)"]
        DevBrowser["Udvikler / Klient Browser<br/>(API-kontrakt)"]
        ExtCal["Apple / Google Kalender<br/>(RFC 5545 .ics Pull)"]
        PushSvc["Browser Push Service<br/>(W3C Web Push / VAPID)"]
        SalaryDK["salary.dk & Bogholder<br/>(UTF-8 BOM CSV Upload)"]
    end

    subgraph DockerHost["Docker Compose Stack (bodyshift_internal bridge netværk)"]
        Nginx["frontend container: Nginx (:8080 -> :80)<br/>Statisk PWA + Single-Origin Reverse Proxy (/api, /ws)"]
        Swagger["swagger-ui container (:8081 -> :8080)<br/>Viser specs/001-bodyshift-mvp/contracts/openapi.yaml (62 paths / 82 ops)"]

        subgraph Backend["backend container: Python 3.13 + FastAPI / Uvicorn (:8000 internt)"]
            direction TB
            Pres["1. Presentation Layer (bodyshift.presentation)<br/>17 REST Routers (/api/v1) · WebSocket (/ws) · Pydantic v2 DTOs · 401/403 RBAC"]
            Biz["2. Business Layer (bodyshift.business)<br/>17 Services · 9-Regel Lov-, Kompetence- & Butiksmotor · Auto-Planlægger<br/>Supplement/CSV Builder · .ics Builder · Fritidsro-filtrering"]
            Data["3. Data Layer (bodyshift.data)<br/>psycopg_pool · UnitOfWork TX · 13 Parameteriserede Repositories · W3C Web Push Gateway"]
            Pres --> Biz
            Biz --> Data
        end

        DB[("db container: PostgreSQL 17 (:5432 internt · pg_isready)<br/>SSOT (31 tabeller i alt) + Named Volume (bodyshift_pgdata)")]
        Data -->|"TCP :5432 · depends_on: db (service_healthy)"| DB
    end

    EmpMobile <-->|"HTTP(S) / REST + WS(S) (HttpOnly Cookie · TLS 1.3 i prod)"| Nginx
    MgrDesktop <-->|"HTTP(S) / REST + WS(S) (HttpOnly Cookie · TLS 1.3 i prod)"| Nginx
    DevBrowser -.->|"API-dokumentation (HTTP :8081)"| Swagger
    ExtCal -->|"GET /api/v1/calendar/{token}.ics"| Nginx
    MgrDesktop -.->|"Downloader CSV -> Uploader"| SalaryDK
    Nginx -->|"Intern proxy (/api, /ws) · depends_on: backend"| Pres
    Data -->|"Krypteret VAPID Push (HTTPS POST)"| PushSvc
    PushSvc -.->|"OS Pop-up Alert"| EmpMobile
```

**Konkret End-to-End Request Trace (`US-11`: Butikschef Anna godkender et vagtbytte):**
1. **Browser (PWA):** `LedigeVagterOgByttePage.tsx` sender `POST /api/v1/swap-requests/{swap_id}/manager-decision` med `credentials: "include"` (`bodyshift_session` `HttpOnly` cookie) og `{"decision": "GODKEND"}` til `:8080`.
2. **Nginx (`frontend/nginx.conf`):** Matcher `location /api/` og videresender internt over `bodyshift_internal` til `http://backend:8000/api/v1/swap-requests/{swap_id}/manager-decision`.
3. **Lag 1 — Presentation (`routes/swaps.py`, `deps.py`):** Validerer DTO (`SwapDecisionRequest`), kører `get_current_user` (SHA-256 cookie-hash → aktiv session + `is_active = TRUE`, ellers `401`), `require_active_password` + `require_manager` (`role == "BUTIKSCHEF"`, ellers `403`), og kalder `SwapService.decide_swap(...)`.
4. **Lag 2 — Business (`services/swap_service.py`, `rules/engine.py`):** Åbner ACID `UnitOfWork`, evaluerer samtlige arbejdstids- og kompetenceregler på godkendelsestidspunktet (blokerer med `409 ComplianceConflictError` ved regelbrud uden gyldig `OverrideInput`).
5. **Lag 3 — Data (`repositories/swap_repo.py`, `schedule_repo.py`, `notification_repo.py`) & PostgreSQL 17:** Tager række-lås (`SELECT ... FOR UPDATE`) på vagten mod samtidige godkendelser, opdaterer `shifts.employee_id`, øger `shifts.version` (`.ics SEQUENCE`), indsætter `shift_assignment_tombstones` (`STATUS:CANCELLED` til tidligere ejer), annullerer konkurrerende bud (`ANNULLERET`), gemmer danske notifikationer og udfører `COMMIT`.
6. **Realtids-broadcast & HTTP-svar:** `NotificationService` sender `swap.updated`, `shift.updated` og `notification.created` over WebSockets (`ConnectionManager`), evaluerer `quiet_on_days_off` i Lag 2 og delegerer selve det udgående krypterede W3C Web Push HTTP-kald nedad til Lag 3 (`data/webpush_gateway.py`), hvorefter Presentation returnerer `200 OK` JSON tilbage til Annas browser på `< 2 sek.`.

### Focus 4 — Valg af 3-Lags Arkitektur & Håndhævelse af Grænser
- **Struktur i `backend/src/bodyshift/`:**
  - `presentation/` (**17 routere**, `ws/`, `schemas/`, `deps.py`, `errors.py`): Kun HTTP/WS-transport, Pydantic-validering, `401`/`403` og fejloversættelse. **Nul** forretningsregler eller SQL.
  - `business/` (**17 services**, **4 regelmoduler**, **2 eksportmoduler**, `exceptions.py`, `models.py`): Al domænelogik — herunder **9 regler** (7 arbejdstids-/kompetenceregler + 2 butiksregler: `MIN_STAFFING_2` og `SHIFT_TYPE_HOURS`) + dansk helligdagsberegning (Meeus/Jones/Butcher påskeformel ekskl. afskaffet *Store Bededag*) + tillægsberegning + deterministisk auto-planlægger + server-side fritidsro-filtrering. **Nul** afhængighed af FastAPI/HTTP, udgående netværks-I/O (`pywebpush`/`requests`/`httpx`) eller `psycopg`.
  - `data/` (`db.py`, `uow.py`, `records.py`, `webpush_gateway.py`, `sql/001_schema.sql`, `seed.py`, **13 repositories**): Al ekstern I/O i nederste lag — PostgreSQL-connection pool, transaktioner, parameteriseret SQL samt udgående W3C Web Push HTTP-gateway (`pywebpush`). Returnerer rene Python-dataclasses opad.
  - `main.py`: Eneste *Composition Root*, der forbinder lagene.
- **Automatisk verifikation af nedadgående afhængigheder:** `backend/tests/architecture/test_layer_boundaries.py` scanner hele kildekoden via Python **AST** (inkl. `importlib`) og fejler øjeblikkeligt, hvis et lag importerer opad, springer et lag over eller lækker `fastapi`, `psycopg` eller udgående HTTP-klienter (`pywebpush`/`requests`/`httpx`) ind i `business/`.
- **Udskiftelighed:** At skifte database kræver kun ændringer i `data/` og Docker-opsætning; at skifte frontend kræver nul ændringer i `business/` eller `data/`.

### Focus 5 — Integration med Virksomhedens & Eksterne Systemer
- **Privat kalendersynk (Apple / Google Kalender):** Standard **RFC 5545 `.ics` pull-feed** (`GET /api/v1/calendar/{token}.ics`) med `VTIMEZONE` (`Europe/Copenhagen`), stabil `UID`, voksende `SEQUENCE` og 30-dages `STATUS:CANCELLED` tombstones. Valgt frem for Google/Apple OAuth2 for 100 % lokal kørbarhed uden eksterne OAuth-hemmeligheder.
- **`salary.dk` & ekstern bogholder:** `GET /api/v1/payroll/export?period=YYYY-MM` genererer **UTF-8 med BOM (`0xEF 0xBB 0xBF`) CSV** med semikolon (`;`), dansk decimalkomma, `ROUND_HALF_UP` og præcise danske overskrifter (`MedarbejderID;Navn;E-mail;Lønperiode;Normaltimer;Aftentimer;Lørdagstimer;Søn- og helligdagstimer;Timeløn (DKK);Tillæg (DKK);Bruttoløn (DKK)`). Udskiftning af `salary.dk` kræver kun tilpasning af `business/exporters/salary_csv.py`.
- **W3C Web Push (VAPID) + Service Worker (`sw.js`):** Standard RFC 8030/8292 push uden Firebase/vendor lock-in, med `404`/`410`-oprydning, brugerstyret `quiet_on_days_off` og automatisk brugerbinding ved log ind/log ud.

### Focus 6 — REST-Design & OpenAPI 3.0.3 API-Kontrakt
- **URL & Ressourcedesign:** Versionspræfiks **`/api/v1/...`**, plural substantiver (`schedules/{id}/shifts`, `swap-requests/{id}/manager-decision`, `time-entries/{id}/approve`, `notifications/read-all`). I alt **62 paths / 82 HTTP-operationer** i `specs/001-bodyshift-mvp/contracts/openapi.yaml`.
- **Dokumentation & Kontraktparitet:** FastAPI tvinges til **`openapi_version="3.0.3"`** i `main.py`; kontrakten mountes read-only i **`swagger-ui`-containeren på `:8081`**. Testen `backend/tests/contract/test_openapi_sync.py` verificerer automatisk 100 % match på stier, metoder, statuskoder, sikkerhed og alle skemaer (`DEFERRED_WAVE2_WAVE3_OPERATIONS = frozenset()`).
- **Breaking-change versionering:** Ikke-brydende udvidelser (valgfrie felter/nye endpoints) forbliver i `/api/v1`; brydende ændringer introduceres under `/api/v2/...` i `presentation/api/` over den samme `business/`-kerne i en udfasningsperiode.

### Focus 7 — Data & Valg af Relationel Database (`PostgreSQL 17`)
- **Begrundelse:** Vagter, kompetencer, tilstands-maskiner på vagtbytter, læsekvitteringer og lovpligtig tidsregistrering er stærkt relationelle og kræver **ACID-transaktioner**, række-låse (`SELECT ... FOR UPDATE` ved konkurrerende vagtbud), eksakte beløb (`NUMERIC(10,2)` uden afrundingsfejl), tidspunkter (`TIMESTAMPTZ` evalueret i `Europe/Copenhagen`) og historik-beskyttelse (`ON DELETE RESTRICT` mod utilsigtet sletning). Dokument- (MongoDB), fil- (SQLite) og vektordatabase blev fravalgt (`R-04`).
- **31 Tabeller i `001_schema.sql` (`SSOT`):**
  - *Butik & Adgang:* `store_settings`, `store_opening_hours`, `employees`, `employee_competencies`, `sessions`
  - *Planlægning & Fravær:* `shift_types`, `planning_periods`, `unavailability_records`, `schedules`, `shifts`, `shift_assignment_tombstones`, `compliance_overrides`, `shift_change_confirmations`, `shift_templates`, `shift_template_items`
  - *Bytte, Sygdom & Drift:* `swap_requests`, `sick_reports`, `checklist_templates`, `checklist_completions`, `handover_notes`
  - *Kommunikation & Push:* `chat_threads`, `chat_thread_members`, `chat_messages`, `announcements`, `announcement_read_receipts`, `notifications`, `notification_preferences`, `push_subscriptions`
  - *Tidsregistrering & Løn:* `time_entries` (`uq_time_entries_single_open_clockin`), `time_entry_audit_logs`, `payroll_exports` (fastfrosset `csv_content` + `csv_sha256`)
- **Persistens, Backup & Restore:** Data ligger på named Docker volume **`bodyshift_pgdata`** (overlever `docker compose down`/`up`). Komprimeret backup og gendannelse sker via dokumenterede `pg_dump -Fc` og `pg_restore --clean --if-exists` kommandoer i `README.md`.

### Focus 8 — Infrastruktur, Docker, Netværk & Drift
- **4-service `docker-compose.yml`:**
  1. `db` (`postgres:17-alpine`) — intern port `5432`, `pg_isready` healthcheck.
  2. `backend` (`python:3.13-slim`, non-root user) — afventer `db` (`condition: service_healthy`), intern port `8000`, kører idempotent skema + seed automatisk ved opstart.
  3. `frontend` (`node:22-alpine` build → `nginx:1.27-alpine`) — eksponerer port **`8080`**, serverer PWA + reverse-proxyer `/api/v1/*` og `/ws` (single-origin så cookies virker problemfrit).
  4. `swagger-ui` (`swaggerapi/swagger-ui:latest`) — eksponerer port **`8081`** med live OpenAPI `3.0.3` kontrakt.
- **Netværksisolering & Fejlhåndtering:** Kun `:8080` og `:8081` er åbne mod host; PostgreSQL (`5432`) og Uvicorn (`8000`) ligger isoleret på `bodyshift_internal`. Ved DB-nedbrud returneres struktureret **`503 Service Unavailable`** med dansk banner i `ConnectionBanner.tsx`, mens React bevarer indtastet formular-state i hukommelsen.
- **Produktion & Mobil-demo:** Lokal mobiltest kører via HTTPS-tunnel (`cloudflared tunnel --url http://localhost:8080`), mens produktionsdrift anbefales i **EU/EEA Cloud (VM/container bag TLS 1.3)** frem for on-prem i baglokalet pga. Annas fjernstyring fra Færøerne, GDPR-datageografi, oppetid og automatiseret backup (`R-10`).

### Focus 9 — Sikkerhed, Autentificering/Autorisation (`401` vs. `403`) & Secrets
- **Autentificering (`401`) vs. Autorisation (`403`):**
  - `get_current_user` validerer `bodyshift_session` (`HttpOnly`, `SameSite=Lax`) SHA-256 mod `sessions` + `is_active = TRUE` → fejl giver **`401 Unauthorized`** (og WebSocket lukkes med **`4401`**; `?token=` i URL afvises altid).
  - `require_active_password` tvinger skift af engangsadgangskode ved første login (**`403 PASSWORD_CHANGE_REQUIRED`** / WS **`4403`**).
  - `require_manager` & ejerskabstjek håndhæver **`403 Forbidden`** (`FORBIDDEN_ROLE`), når en `BUTIKSMEDARBEJDER` forsøger chef-endpoints, andres løn/tidsregistrering eller private 1-til-1-chats.
- **GDPR & Secrets-hygiejne:** `Argon2id` password-hashing, nul telefonnumre i hele systemet, nul kollega-løn/sygenoter i DTO'er (`test_rbac_gdpr_revocation.py`), `.env` gitignored, ingen rigtige secrets i Git-historik eller Compose, auto-genereret dev-VAPID i `store_settings` når env-variabler er tomme, samt dokumenteret *Secret-Leak & Rotation Runbook* i `README.md` (`TRUNCATE TABLE sessions`, nulstilling af `calendar_token`).

### Focus 10 — AI, Prompts, Kildekodeejerskab & Arkitekturkritik
- **Struktureret AI-styring:** Gemini 4 modelpolitik (`Carbon` til arkitektur/plan/converge, `Neon` til spec/tasks/kerne-logik/sikkerhed, `Hydrogen` til CRUD/UI/dokumentation) + dokumenterede nøgleprompts og kritiske AI-kode-reviews i `docs/prompt-log.md`.
- **AI-beslutning ændret af teamet (`R-05`):** AI foreslog oprindeligt *stateless JWT tokens i `localStorage` og `?token=` i WebSocket-URL*. Teamet afviste dette og tvang **PostgreSQL-backed `HttpOnly` sessions** igennem, fordi `US-01` kræver øjeblikkelig spærring ved deaktivering (`< 1s`), og `localStorage`/URL-tokens skaber XSS- og log-lækagerisiko. (Flere andre review-ændringer som normaltimer-først pausefradrag og fastfrosset `csv_content`-snapshot er ligeledes dokumenteret i `prompt-log.md`.)
- **Største arkitektoniske svaghed i produktion (`R-10`):** `ConnectionManager` holder aktive WebSocket-forbindelser i **én proces' RAM** i `backend`. Skulle løsningen skaleres horisontalt til flere backend-containere (f.eks. ved kædeudrulning), ville WebSocket-broadcasts kræve en delt pub/sub-bus (Redis Pub/Sub eller PostgreSQL `LISTEN/NOTIFY`). Desuden er ekstern `.ics`-synk pull-baseret (Google Calendar opdaterer kun hver ~12.–24. time), hvorfor akutte ændringer afhænger af in-app WebSockets og W3C Web Push.
- **Synligt ejerskab i Git:** Alle tre gruppemedlemmer har løbende godkendte, testverificerede og task-mærkede commits direkte i repoet (`naghdeh`/`jnaghdeh`, `Amiraelk1006`, `MrPandahs`).

---

## 6. Aktuel Status & Huskeliste før Eksamensaflevering (`16/12 kl. 12:00`)

- **Implementeringsstatus (`2026-12-06`):** Alle **35 batches / 182 tasks (`T001`–`T182`)** i `tasks.md` og `implementerings-batches.md` samt alle fejlfund i `noter_til_vores_system_der_skal_rettes_op_på.md` er gennemført og markeret `[X]`.
- **Verificeringsstatus (`docs/converge-report.md`):** `/speckit-converge` er kørt og bestået (`182 / 182` tasks, `0` åbne huller, **`242` backend-tests + `56` frontend-tests bestået**, `0` lint-/typefejl) på tværs af alle testsuiter (`test_templates_absence.py`, `test_checklists_handover.py`, `test_auto_schedule.py`, `test_batch27_post_verification.py`, `frontend/tests/batch27..35.test.mjs`).
- **Udestående punkter inden endelig aflevering:**
  1. **Opdatér `context/teacher/images/Brugerrejse/Fase 4 - Anbefalinger.png`** (hvis den skal med i rapporten/bilag) og vedlæg resultaterne fra `context/team/Brugertest/brugertest-resultater.md` i rapporten/bilag.
  2. **Skriv eksamensrapporten (`maks. 30 normalsider`):** Brug strukturen fra `Analyse og procesrækkefølge.md`, indsæt nøglemodeller i teksten og støttemodeller i PDF-bilag, husk Harvard-referencer, GitHub-link, udvalgte prompts fra `docs/prompt-log.md` og fundene fra tænke-højt-testen.
