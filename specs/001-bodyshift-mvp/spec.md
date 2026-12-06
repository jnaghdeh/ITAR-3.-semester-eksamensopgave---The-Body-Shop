# Feature Specification: BodyShift — Unified Shift Scheduling, Swap, Chat & Time-Tracking Platform

**Feature Branch**: `main` (`specs/001-bodyshift-mvp`)

**Created**: 2026-11-30

**Status**: Ready for Implementation

**Input**: User description: "Unified MVP specification for BodyShift covering all 19 Danish user stories (US-01 through US-19) across Epics E1–E5 for an independent The Body Shop store: secure role-based access without private phone numbers, shift scheduling with real-time Danish labour-law and competency checks, shift swaps and acute sick-leave coverage, contextual shift chat and operations announcements with device notification pop-ups, private Apple/Google calendar sync, and legal time tracking with salary.dk payroll export."

## Clarifications

### Session 2026-11-30

- Q: Which calculation rules should the labour-law and competency engine enforce for the 48-hour average, mandatory breaks on shifts of 6 hours or longer, and opening/closing keyholder coverage? (OQ-1) → A: Rolling 17-week net-hours average (excluding unpaid breaks); minimum 30-minute contiguous unpaid break required on shifts of 6 hours or longer (`>= 6 hours` gross duration, deducted from net working hours); at least one *Åbne-/lukkeansvarlig* required during the first 30 minutes from store opening and final 30 minutes until store closing on every open business day.
- Q: Which store operating defaults should govern opening hours for gap detection, shift types, post-deadline unavailability edits, and automatic swap-request expiry? (OQ-2) → A: Opening hours configurable by *Butikschef*, seeded as Mon–Fri 10:00–19:00, Sat–Sun 10:00–16:30, Danish public holidays closed by default; colour-coded shift types *Åbnevagt*, *Mellemvagt*, *Lukkevagt*, and *Vareopfyldning*; unavailability deadline locks employee self-service edits while *Butikschef* can still record agreed changes on their behalf; pending swap requests auto-expire 24 hours after creation or 2 hours before shift start (whichever comes first) while awaiting colleague response, and at shift start while awaiting manager approval (full rules in `FR-008`–`FR-010`, `FR-020`).
- Q: Which CSV format and supplement calculation rules should be used for the `salary.dk` payroll export and store wage-cost estimates? (OQ-3) → A: UTF-8 with BOM CSV using semicolon (`;`) delimiter, Danish decimal comma, and Danish headers (`MedarbejderID;Navn;E-mail;Lønperiode;Normaltimer;Aftentimer;Lørdagstimer;Søn- og helligdagstimer;Timeløn (DKK);Tillæg (DKK);Bruttoløn (DKK)`); configurable fixed DKK/hour supplement rates seeded to weekday after 18:00 (+29 kr./t), Saturday after 15:00 (+52 kr./t), and all day Sunday & Danish public holidays (+58 kr./t) (full rules in `FR-031`, `FR-032`).
- Q: How should the system handle unapproved time entries and deviations when the store manager exports payroll to `salary.dk`? (FR-032) → A: Auto-approve normal clocked shifts on clock-out when actual start and end times match planned times within ±5 minutes (entries outside ±5 minutes or with employee-submitted corrections enter *Afventer godkendelse*); hard-block payroll export whenever open clock-ins (*Registreret*), pending *Afventer godkendelse*, or unresubmitted *Returneret* entries remain in the pay period, listing all unresolved entries (full rules in `FR-029`–`FR-032`).
- Q: Since BodyShift runs completely locally via `docker compose up` without an external email server, how should a newly created employee receive initial login access? (FR-001) → A: System generates a one-time temporary password displayed once to the *Butikschef* upon employee creation (and password reset), requiring the employee to set a new personal password immediately upon first login before accessing store features.

## User Scenarios & Testing *(mandatory)*

BodyShift serves two internal user groups in an independent **The Body Shop** retail store (`T1`, `TM1`, `TM2`):

- **Butikschef (Store Manager):** Responsible for staff profiles, shift planning (including remotely), labour-law and competency compliance, shift-swap and absence approvals, operational announcements, time-tracking verification, and monthly payroll export.
- **Butiksmedarbejder (Store Employee, 18+ full-time/part-time):** Uses primarily a smartphone to view personal and store schedules, sync shifts to a private calendar, submit unavailability/vacation wishes, report acute sickness, swap or claim open shifts, communicate in shift/team chats without sharing a private phone number, and clock working hours.

Per Principle I and Principle II of the BodyShift Constitution, all 19 user stories (`US-01`–`US-19`) from `context/team/User Story.md` (`TM2`) are included in Danish and ordered by priority wave (`P1` = Wave 1 Must Have, `P2` = Wave 2 Should Have, `P3` = Wave 3 Could Have):

| Epic | Story IDs | Priority & Wave | Primary Process / VPC Focus |
|---|---|---|---|
| **E1: Brugeradgang, medarbejderprofiler & kompetencer (GDPR)** | `US-01`–`US-02` | `P1` (Wave 1 — Must Have) | Access control, competency profiles, privacy without private phone numbers |
| **E2: Vagtplanlægning, utilgængelighed & automatisk regelkontrol** | `US-03`–`US-07` | `P1` (Wave 1 — Must Have) | Remote draft planning, Danish labour-law & competency checks, SSOT schedule, private calendar sync |
| **E3: Vagtbytte, ledige vagter & akut sygdomsdækning** | `US-10`–`US-13` | `P1` (Wave 1 — Must Have) | Pre-validated colleague swaps, open-shift marketplace, one-click manager approval, acute sick coverage |
| **E4: Intern kommunikation, kontekstbaseret vagtchat & drift** | `US-14`–`US-16` | `P1` (Wave 1 — Must Have) | Shift-linked chat with takeover action, announcement board with read receipts, 1-to-1/group chat & quiet mode |
| **E5: Digital tidsregistrering, afvigelser & løngrundlag** | `US-18`–`US-19` | `P1` (Wave 1 — Must Have) | Active clock-in/out, deviation requests, legal audit trail, `salary.dk` payroll export |
| **E2 (Extended): Skabeloner, budget & samlet fravær** | `US-08`–`US-09` | `P2` (Wave 2 — Should Have) | Multi-week templates, contract-norm/wage-cost tracking, consolidated vacation/absence approval |
| **E4 (Extended): Vagttjeklister & overlevering** | `US-17` | `P3` (Wave 3 — Could Have) | Opening/closing checklists and shift-to-shift handover notes |

---

### User Story 1 — US-01: Administrere medarbejderprofiler, normtimer og kompetencer (Priority: P1)

- **Epic & Traceability:** Epic 1 (`E1`) | Fase 3: *Lovkrav & Kompetencekontrol* + *Kommunikation & Vagtbytte* (GDPR for fratrådte) | VPC Chef: J2, J3, P2, PS1, PR2, GC1 | VPC Medarbejder: P4, PR1
- **User Story (DA):** Som butikschef ønsker jeg at kunne oprette, redigere og deaktivere medarbejderprofiler med kontraktnorm, lønsats og kompetencer (herunder åbne-/lukkeansvarlig, erfaren og nyansat), så adgang styres sikkert og systemet kender teamets kvalifikationer ved planlægning.

**Why this priority**: Foundational Wave 1 (`Must Have`) capability — every scheduling rule, competency check, role permission, and payroll calculation depends on accurate employee profiles, competencies, and immediate offboarding control.

**Independent Test**: Sign in as *Butikschef*, create and edit employee profiles with all three competency tags (*Åbne-/lukkeansvarlig*, *Erfaren*, *Nyansat*), verify a *Butiksmedarbejder* is denied access to staff administration, then deactivate an employee and confirm their login and private calendar access are blocked immediately while historical shifts and time records remain intact.

**Acceptance Scenarios**:

1. **Givet** at jeg er logget ind som butikschef, **når** jeg opretter en medarbejder med navn, e-mail, rolle, kontraktnorm, timeløn og kompetencemærkater (*Åbne-/lukkeansvarlig*, *Erfaren*, *Nyansat*), **så** gemmes profilen og medarbejderen kan inviteres til systemet uden deling af private telefonnumre.
2. **Givet** at en medarbejder stopper i butikken, **når** jeg deaktiverer profilen, **så** spærres brugerens adgang øjeblikkeligt, mens historiske vagt- og tidsdata bevares af hensyn til lovpligtig dokumentation.
3. **Givet** at en medarbejder ikke har rollen butikschef, **når** vedkommende forsøger at tilgå personaleadministrationen, **så** afvises adgangen.

---

### User Story 2 — US-02: Sikker adgang til egen arbejdsprofil uden deling af privat telefonnummer (Priority: P1)

- **Epic & Traceability:** Epic 1 (`E1`) | Fase 3: *Kommunikation & Vagtbytte* (GDPR og adskillelse fra privat WhatsApp) | VPC Chef: P2, PS1, PR2 | VPC Medarbejder: J3, P4, G2, PR1, GC2
- **User Story (DA):** Som butiksmedarbejder ønsker jeg at kunne logge sikkert ind på min personlige arbejdsprofil i systemet, så jeg har adgang til mine egne vagter, timer og beskeder i et lukket arbejdsmiljø uden at eksponere mit private telefonnummer.

**Why this priority**: Foundational Wave 1 (`Must Have`) capability — establishes authenticated employee self-service on mobile and enforces GDPR separation between work identity and private contact information.

**Independent Test**: Sign in on a mobile screen with valid active employee credentials and verify access to personal shifts, hours, and messages with zero private phone numbers visible anywhere to colleagues; attempt sign-in with invalid credentials or a deactivated account and verify clear Danish rejection feedback.

**Acceptance Scenarios**:

1. **Givet** at jeg har en aktiv medarbejderkonto, **når** jeg logger ind med korrekte legitimationsoplysninger, **så** får jeg adgang til medarbejderfunktionerne og mine egne personlige data (herunder egne timer), uden at mit private telefonnummer vises for kolleger.
2. **Givet** at jeg indtaster forkerte legitimationsoplysninger eller min konto er deaktiveret, **når** jeg forsøger at logge ind, **så** afvises adgangen med en klar fejlmeddelelse.

---

### User Story 3 — US-03: Indmelde utilgængelighed og ferieønsker inden deadline (Priority: P1)

- **Epic & Traceability:** Epic 2 (`E2`) | Fase 3: *Vagtplan & Fjernstyring* | BPMN TO-BE (Fase 1) | VPC Chef: J1, PS5 | VPC Medarbejder: J4, G6, PS6, GC6
- **User Story (DA):** Som butiksmedarbejder ønsker jeg nemt at kunne indmelde dage og tidsrum, hvor jeg er utilgængelig eller ønsker ferie inden planlægningsdeadlinen, så mine eksamener, fritidsaktiviteter og ferieønsker indgår direkte i vagtplanen uden rod i en gruppechat.

**Why this priority**: Wave 1 (`Must Have`) input to the scheduling process — replaces scattered WhatsApp wish messages with structured, deadline-governed availability data directly visible in the planner.

**Independent Test**: Open a planning period with a future deadline as *Butikschef*, verify employees receive a deadline notification, submit unavailability/vacation wishes as *Butiksmedarbejder* before the deadline and confirm they appear in the manager's planning view, then advance past the deadline and confirm edits are locked with Danish guidance.

**Acceptance Scenarios**:

1. **Givet** at butikschefen har åbnet en planlægningsperiode med en deadline, **når** perioden åbnes, **så** modtager jeg en notifikation med angivelse af deadlinen.
2. **Givet** at deadlinen ikke er overskredet, **når** jeg registrerer utilgængelighed eller et ferieønske for konkrete datoer/tidsrum i selvbetjeningen, **så** gemmes registreringen på min profil og vises direkte for butikschefen i planlægningsoversigten.
3. **Givet** at deadlinen er udløbet, **når** jeg forsøger at ændre utilgængelighed for perioden, **så** låses indmeldingen, og systemet oplyser, at ændringer skal aftales direkte med butikschefen.

---

### User Story 4 — US-04: Udarbejde og redigere vagtplan i kladdetilstand (inkl. fjernstyring) (Priority: P1)

- **Epic & Traceability:** Epic 2 (`E2`) | Fase 3: *Vagtplan & Fjernstyring* (eliminerer papirplan og afhængighed af fysisk tilstedeværelse fra Færøerne) | VPC Chef: J1, P3, PS1, PS5, PR3, GC2
- **User Story (DA):** Som butikschef ønsker jeg at kunne oprette, ændre og slette vagter i en visuel kladdetilstand uafhængigt af min fysiske lokation, så jeg kan lægge hele bemandingskabalen færdig i ro og mag, før medarbejderne ser planen.

**Why this priority**: Wave 1 (`Must Have`) core scheduling workflow — enables the store manager to build schedules remotely without disturbing staff with half-finished changes while visually spotting uncovered store opening hours.

**Independent Test**: Create a draft schedule as *Butikschef*, add/edit/delete shifts across day/week/month views, confirm zero notifications are sent and the draft is invisible to *Butiksmedarbejder* users, and verify that any uncovered interval within store opening hours is visually flagged.

**Acceptance Scenarios**:

1. **Givet** at jeg arbejder i en vagtplankladde (dag-, uge- eller månedsvisning), **når** jeg opretter, redigerer eller sletter en vagt med starttid, sluttid, pause, vagttype og medarbejder, **så** gemmes ændringen straks i kladden uden at sende notifikationer til medarbejderne.
2. **Givet** at en vagtplan har status *Kladde*, **når** en butiksmedarbejder åbner sin vagtplan, **så** er kladden ikke synlig for medarbejderen.
3. **Givet** at butikken har faste åbningstider, **når** der mangler bemanding i et tidsrum inden for åbningstiden, **så** markeres bemandingshullet tydeligt i planlægningsoversigten.

---

### User Story 5 — US-05: Automatisk realtidskontrol af arbejdstidsregler og kompetencer (med logget nød-override) (Priority: P1)

- **Epic & Traceability:** Epic 2 (`E2`) | Fase 3: *Lovkrav & Kompetencekontrol* | VPC Chef: J2, J3, J7, P1, P6, G1, G3, PS2, PR1, GC1, GC3 | VPC Medarbejder: P6, PR5
- **User Story (DA):** Som butikschef ønsker jeg automatiske realtidsadvarsler, hvis en vagt bryder arbejdstidsregler, medarbejderens fravær eller kompetencekrav - med mulighed for dokumenteret tilsidesættelse i særlige nødstilfælde - så lovgivning og sikker bemanding overholdes uden at afhænge af min hukommelse.

**Why this priority**: Wave 1 (`Must Have`) legal and operational safety core — protects the store owner from statutory compensation claims and unsafe floor staffing (missing keyholders or solo new hires).

**Independent Test**: Attempt to assign shifts violating each rule (11h daily rest, >6 consecutive working days / missing weekly day off, >48h/week 4-month average, shift >=6h without break, double-booking, approved absence/unavailability, missing *Åbne-/lukkeansvarlig* at open/close, *Nyansat* working alone); verify immediate specific Danish warnings and default save/publish blocking, then execute a manager override with a written reason and confirm the audit log records rule, timestamp, manager, and justification.

**Acceptance Scenarios**:

1. **Givet** at jeg tildeler en medarbejder en vagt, **når** vagten udløser brud på 11-timers daglig hvile, manglende ugentligt fridøgn (over 6 arbejdsdage i træk), overskridelse af 48-timers gennemsnittet over 4 måneder, manglende indlagt pause på vagter på 6 timer eller derover, dobbeltbooking eller godkendt fravær/utilgængelighed, **så** viser systemet straks en tydelig advarsel med angivelse af den præcise regel.
2. **Givet** at der planlægges bemanding på en dag, **når** åbning eller lukning mangler en medarbejder med kompetencen *Åbne-/lukkeansvarlig*, en *Vareopfyldning*-vagt tildeles en medarbejder uden *Åbne-/lukkeansvarlig*, eller en medarbejder med mærkatet *Nyansat* sættes til at arbejde alene, **så** viser systemet straks en kompetenceadvarsel.
3. **Givet** at der findes en aktiv regel- eller kompetenceadvarsel, **når** jeg forsøger at gemme eller udgive vagtplanen, **så** blokerer systemet som standard handlingen, indtil konflikten er løst.
4. **Givet** at der foreligger et særligt nødstilfælde med en aktiv advarsel, **når** jeg som butikschef aktivt vælger at tilsidesætte (*override*) advarslen og indtaster en obligatorisk begrundelse, **så** tillades handlingen, og både regelbrud, tidsstempel, ansvarlig chef og begrundelse gemmes i en sporbar log.

---

### User Story 6 — US-06: Udgive vagtplan som én fælles sandhedskilde (SSOT) (Priority: P1)

- **Epic & Traceability:** Epic 2 (`E2`) | Fase 3: *Vagtplan & Fjernstyring* (erstatter slørede billeder af papirplan) | VPC Chef: J1, P3, PS1, PR3 | VPC Medarbejder: P3, G1, PR3
- **User Story (DA):** Som butikschef ønsker jeg at kunne godkende og udgive en færdig vagtplankladde med ét klik, så alle medarbejdere øjeblikkeligt får besked og altid ser den samme, 100 % opdaterede vagtplan.

**Why this priority**: Wave 1 (`Must Have`) core outcome — replaces outdated photos of paper schedules in WhatsApp with one authoritative published schedule across the entire store.

**Independent Test**: Publish a conflict-free draft schedule as *Butikschef*, confirm status changes to *Udgivet* and all assigned employees immediately see the schedule and receive a notification; modify one published shift and confirm affected employees receive an explicit change notification.

**Acceptance Scenarios**:

1. **Givet** at en vagtplankladde er uden uløste (ikke-tilsidesatte) regelkonflikter, **når** jeg udgiver planen, **så** ændres dens status til *Udgivet* og bliver øjeblikkeligt synlig som den gældende version for alle berørte medarbejdere.
2. **Givet** at en vagtplan udgives eller en allerede udgivet vagt ændres af chefen, **når** opdateringen gemmes, **så** udsendes en automatisk notifikation til de berørte medarbejdere med tydelig angivelse af ændringen.

---

### User Story 7 — US-07: Se "Min vagtplan", Vagtoversigt og synkronisere med privat kalender (Priority: P1)

- **Epic & Traceability:** Epic 2 (`E2`) | Fase 3: *Vagtplan & Fjernstyring* (slipper for forældede billeder og manuel kalenderindtastning) | BPMN TO-BE (Fase 1 & 2) | VPC Medarbejder: J1, J3, J6, P3, P7, G1, G5, PS1, PS5, PR3, PR6, GC1, GC5
- **User Story (DA):** Som butiksmedarbejder ønsker jeg et hurtigt, slanket mobiloverblik på *"Min vagtplan"* med direkte ind-/udstempling på dagens vagt, en uddybende *"Vagtoversigt"* (med mine egne vagter først samt mulighed for at se kolleger og hele teamet) og automatisk synkronisering til min private kalender, så jeg altid har overblik uden at drukne i tekst.

**Why this priority**: Wave 1 (`Must Have`) primary daily touchpoint for employees — delivers mobile clarity on personal shifts, co-workers on duty, and automatic private calendar synchronisation without leaking private colleague data.

**Independent Test**: Open *"Min vagtplan"* and *"Vagtoversigt"* on a smartphone viewport as *Butiksmedarbejder*, verify compact shift rows with inline clock-in/out on today's shift and full shift details + co-workers (with zero private contact details or wages) upon opening a shift in *"Vagtoversigt"*, then subscribe to the personal calendar feed and verify newly published, edited, and swapped-away shifts are added, updated, and cancelled in the calendar feed.

**Acceptance Scenarios**:

1. **Givet** at der findes en udgivet vagtplan, **når** jeg åbner *"Min vagtplan"* på mobilen, **så** vises mine vagter som kompakte, aflange kort med dato, tidspunkt, vagttype, pause, tjekliste samt direkte *"Stempel ind"* / *"Stempel ud"* på dagens vagt, og tryk på vagten åbner dens fulde detaljer i *Vagtoversigt*.
2. **Givet** at jeg vil se detaljer om vagten eller butikkens bemanding, **når** jeg åbner *Vagtoversigt*, **så** vises mine egne vagter som udgangspunkt (med filter til en bestemt kollega eller hele butiksteamet i realtid), og tryk på en vagt viser kolleger, pause, tjekliste, vagtchat samt evt. *"Byt vagt"* og *"Meld syg"* (uden adgang til kollegers private kontaktoplysninger eller løndata).
3. **Givet** at jeg har aktiveret kalendersynkronisering med min private mobilkalender (Apple/Google), **når** en ny vagtplan udgives, eller en af mine vagter ændres eller byttes væk, **så** oprettes, opdateres eller fjernes vagten automatisk i min private kalender.

---

### User Story 8 — US-10: Bytte vagter, opslå og overtage ledige vagter med smarte kollegaforslag og statussporing (Priority: P1)

- **Epic & Traceability:** Epic 3 (`E3`) | Fase 3: *Kommunikation & Vagtbytte* + *Lovkrav & Kompetencekontrol* | BPMN TO-BE (Fase 2) | VPC Chef: J3, PS2, PS3 | VPC Medarbejder: J2, J6, P2, P6, G3, PS3, PR2, PR5, GC3
- **User Story (DA):** Som butiksmedarbejder ønsker jeg direkte fra mobilen at kunne bytte eller overdrage en vagt med smarte forslag til kvalificerede kolleger, opslå eller tage ledige ekstravagter og følge live status på mine anmodninger, så vagtbytter afklares hurtigt uden afslag og uden at drukne i en gruppechat.

**Why this priority**: Wave 1 (`Must Have`) core employee flexibility workflow — eliminates chaotic WhatsApp swap threads and prevents illegal or unqualified swap agreements before they reach the manager.

**Independent Test**: From mobile as *Butiksmedarbejder*, initiate a 1-to-1 swap, a direct handover, and an open-shift post; verify only free, qualified, rule-compliant colleagues are suggested and able to claim the shift, and confirm live status transitions (*Afventer kollega* → *Afventer chefens godkendelse* → *Godkendt / Afvist*) without changing the published schedule prior to manager approval.

**Acceptance Scenarios**:

1. **Givet** at jeg har en kommende udgivet vagt, **når** jeg starter en direkte bytteanmodning (1-til-1 eller overdragelse) eller opslår vagten under *Ledige vagter*, **så** filtrerer og foreslår systemet kun kolleger, der har fri, har de påkrævede kompetencer (fx *Åbne-/lukkeansvarlig*) og ikke bryder arbejdstidsreglerne.
2. **Givet** at der findes opslåede ledige vagter (herunder vagter mærket *"Ledig grundet Sygdom"*), **når** jeg som kvalificeret og ledig medarbejder åbner oversigten *Ledige vagter* og byder ind på en vagt, **så** sendes mit bud automatisk til butikschefens godkendelse - vagter jeg ikke lovligt eller kompetencemæssigt kan tage, kan ikke overtages direkte.
3. **Givet** at jeg har indgående eller udgående vagtbytteanmodninger, **når** jeg åbner min bytteoversigt, **så** kan jeg følge live status gennem hele forløbet (*Afventer kollega* → *Afventer chefens godkendelse* → *Godkendt / Afvist*), og vagtplanen ændres først ved chefens godkendelse.

---

### User Story 9 — US-11: Godkende eller afvise forhåndsvaliderede vagtbytter med ét klik (Priority: P1)

- **Epic & Traceability:** Epic 3 (`E3`) | Fase 3: *Kommunikation & Vagtbytte* + *Lovkrav & Kompetencekontrol* | BPMN TO-BE (Fase 2) | VPC Chef: J2, J3, P1, P3, G2, G3, PS2, PS3, PR1, PR3, GC2, GC3 | VPC Medarbejder: P2, P3, G3, PR2, PR3
- **User Story (DA):** Som butikschef ønsker jeg at få forhåndsvaliderede vagtbytteanmodninger præsenteret med tydeligt regel- og kompetencetjek, så jeg kan godkende eller afvise med ét klik og få vagtplanen opdateret automatisk for alle.

**Why this priority**: Wave 1 (`Must Have`) manager decision workflow — cuts manual cross-checking and schedule re-writing down to a single informed click while maintaining legal compliance.

**Independent Test**: Open a colleague-accepted swap request as *Butikschef*, verify rule and competency compliance status is displayed immediately, click *Godkend* and confirm the published schedule, calendar feed, and notifications update for both employees; repeat with *Afvis* and confirm the original schedule remains untouched and both employees are notified.

**Acceptance Scenarios**:

1. **Givet** at to medarbejdere er enige om et vagtbytte eller en medarbejder har budt ind på en ledig vagt, **når** jeg åbner anmodningen, **så** viser systemet øjeblikkeligt, om ændringen overholder alle arbejdstidsregler og kompetencekrav.
2. **Givet** at byttet overholder reglerne (eller jeg i et særligt nødstilfælde foretager en logget tilsidesættelse med begrundelse), **når** jeg klikker *Godkend*, **så** opdateres vagtplanen og den synkroniserede kalender automatisk for de berørte medarbejdere, og begge modtager en bekræftelsesnotifikation.
3. **Givet** at jeg klikker *Afvis* på en bytteanmodning, **når** afvisningen gemmes, **så** forbliver den oprindelige vagtplan uændret, og begge medarbejdere får besked om afvisningen.

---

### User Story 10 — US-12: Melde akut sygdom direkte i appen (Priority: P1)

- **Epic & Traceability:** Epic 3 (`E3`) | Fase 3: *Kommunikation & Vagtbytte* | BPMN AS-IS & TO-BE (Fase 2) | VPC Chef: J3, P4, PS3 | VPC Medarbejder: J4, G6, PS6, GC6
- **User Story (DA):** Som butiksmedarbejder ønsker jeg hurtigt at kunne melde akut sygdom på en vagt med en kort note direkte i appen, så butikschefen straks får besked og kan igangsætte vagtdækning uden rod i en gruppechat.

**Why this priority**: Wave 1 (`Must Have`) acute operational workflow — ensures sick leave is immediately recorded as absence and escalated to the store manager without exposing health notes in group chats.

**Independent Test**: Select one or more upcoming/in-progress scheduled shifts as *Butiksmedarbejder*, confirm the mandatory confirmation pop-up and submit an acute sick report with a short note; verify the report enters *Afventer chefens godkendelse* (`AFVENTER_CHEF`) and triggers an immediate urgent notification to the *Butikschef* (keeping the health note private from colleagues); approve as *Butikschef* and confirm the shift(s) are immediately marked sick-reported (`is_sick_reported = true`), removed from active floor coverage, and visible as registered absence in the employee's overview, and verify the *Butikschef* can revert the decision within the 15-minute grace window.

**Acceptance Scenarios**:

1. **Givet** at jeg har én eller flere kommende eller igangværende planlagte vagter, **når** jeg bekræfter sygemeldingen med eventuel kort bemærkning i selvbetjeningen, **så** oprettes sygemeldingen med status *Afventer chefens godkendelse*, og butikschefen modtager en øjeblikkelig haste-notifikation.
2. **Givet** at butikschefen godkender min sygemelding (eller registrerer sygdom direkte på mine vegne), **når** godkendelsen gemmes, **så** markeres vagten straks som sygemeldt i vagtplanen og fremgår tydeligt som registreret fravær i min vagt- og fraværsoversigt (med 15 minutters fortrydelsesfrist for chefen, så længe vagten ikke er overtaget).

---

### User Story 11 — US-13: Frigive akut sygemeldt vagt som "Ledig grundet Sygdom" med ét klik (Priority: P1)

- **Epic & Traceability:** Epic 3 (`E3`) | Fase 3: *Kommunikation & Vagtbytte* + *Lovkrav & Kompetencekontrol* | BPMN TO-BE (Fase 2) | VPC Chef: J3, P4, G3, PS3, PR4, GC3 | VPC Medarbejder: J2, J6, PS3, GC3
- **User Story (DA):** Som butikschef ønsker jeg med ét klik at kunne frigive en akut sygemeldt vagt som *"Ledig grundet Sygdom"* til ledige, kvalificerede kolleger, så bemandingshuller i butikken lukkes hurtigt uden ventetid på gulvet.

**Why this priority**: Wave 1 (`Must Have`) store continuity workflow — enables rapid, compliant replacement coverage when unexpected illness threatens store operations.

**Independent Test**: Open a sick-reported shift as *Butikschef*, click *Frigiv akut vagt*, verify it immediately appears under *Ledige vagter* labelled *"Ledig grundet Sygdom"* and sends urgent notifications only to free, qualified, rule-compliant colleagues, then claim it as an eligible colleague, approve as manager, and verify the schedule updates for the whole team.

**Acceptance Scenarios**:

1. **Givet** at en medarbejder har meldt sig syg på en vagt, **når** jeg vælger *Frigiv akut vagt*, **så** vises vagten øjeblikkeligt under *Ledige vagter* mærket *"Ledig grundet Sygdom"*, og der sendes en haste-notifikation til kolleger, der har fri, opfylder kompetencekravene og overholder arbejdstidsreglerne.
2. **Givet** at en kvalificeret kollega melder sig til den akutte vagt og jeg godkender tildelingen, **når** vagten tildeles, **så** opdateres vagtplanen for alle, og øvrige kolleger ser straks, at vagten er dækket.

---

### User Story 12 — US-14: Kontekstbaseret vagtchat direkte på den enkelte vagt (Priority: P1)

- **Epic & Traceability:** Epic 4 (`E4`) | Fase 3: *Kommunikation & Vagtbytte* (vagtændringer drukner ikke i generel WhatsApp-snak) | BPMN TO-BE (Fase 2) | VPC Chef: PS6, PR2 | VPC Medarbejder: J2, J6, P2, G3, PS2, PR2
- **User Story (DA):** Som butiksmedarbejder ønsker jeg at kunne åbne og skrive i en chattråd direkte tilknyttet en konkret vagt med mulighed for at overtage vagten direkte fra chatten, så spørgsmål og vagtbytter altid har den rette dato, tid og rolle som kontekst.

**Why this priority**: Wave 1 (`Must Have`) signature differentiator over WhatsApp — binds conversation directly to a concrete shift and connects discussion to structured, manager-approved shift takeover.

**Independent Test**: Open a specific shift from the schedule or *Ledige vagter*, send a message in its shift chat thread and verify date, time window, and shift type context are displayed automatically; on an open shift thread, click *"Overtag"* as an eligible colleague and confirm a validated swap/claim request is submitted for manager approval without altering the live schedule prematurely.

**Acceptance Scenarios**:

1. **Givet** at jeg ser en specifik vagt i vagtplanen eller under *Ledige vagter*, **når** jeg starter eller åbner vagtens chattråd og sender en besked, **så** vises beskeden med automatisk reference til vagtens dato, tidsrum og vagttype.
2. **Givet** at en vagt er opslået som ledig i en kontekstbaseret vagtchat, **når** en kvalificeret kollega klikker *"Overtag"* direkte fra chatten, **så** oprettes en vagtbytteanmodning til regelkontrol og chefens godkendelse - aftalen ændrer først vagtplanen, når chefen godkender.

---

### User Story 13 — US-15: Dedikeret opslagstavle til officielle driftsbeskeder med læsekvittering (Priority: P1)

- **Epic & Traceability:** Epic 4 (`E4`) | Fase 3: *Kommunikation & Vagtbytte* (vigtig driftsinfo drukner ikke i daglig chat) | VPC Chef: J8, P7, G6, PS6, PR6, GC6 | VPC Medarbejder: J7, G7, PS2, GC7
- **User Story (DA):** Som butikschef ønsker jeg en separat opslagstavle, hvor jeg kan udsende officielle driftsbeskeder til hele teamet eller udvalgte kompetencegrupper og se læsekvitteringer, så jeg ved, at vigtig information om kampagner, varelevering og åbningstider er nået frem.

**Why this priority**: Wave 1 (`Must Have`) operational communication capability — separates binding store announcements from everyday chat noise and gives the manager visibility into who has read critical updates.

**Independent Test**: Publish an announcement targeted to all staff and another targeted only to *Åbne-/lukkeansvarlige* as *Butikschef*; verify targeted employees receive notifications and see the post on the dedicated announcement board, and confirm opening/acknowledging the post records a read receipt showing read vs. unread staff to the manager.

**Acceptance Scenarios**:

1. **Givet** at jeg er logget ind som butikschef, **når** jeg opretter et driftsopslag og vælger modtagergruppe (alle ansatte eller en kompetencegruppe som fx *Åbne-/lukkeansvarlige*), **så** publiceres opslaget på den dedikerede opslagstavle adskilt fra den daglige chat og udløser en notifikation.
2. **Givet** at et driftsopslag er publiceret, **når** en butiksmedarbejder åbner opslagstavlen og klikker *"Markér som læst"*, **så** præsenteres opslaget overskueligt uden støj fra daglig chat, og en læsekvittering registreres, så butikschefen kan se præcis, hvem der har læst beskeden, og hvem der mangler.

---

### User Story 14 — US-16: Direkte beskeder, gruppechat og brugerstyrede notifikationer for fritidsro (Priority: P1)

- **Epic & Traceability:** Epic 4 (`E4`) | Fase 3: *Kommunikation & Vagtbytte* (respekt for fritid og fuld erstatning af privat WhatsApp) | VPC Chef: J6, P2, PR2 | VPC Medarbejder: J3, P1, P4, G2, PS2, PR1, GC2
- **User Story (DA):** Som butiksmedarbejder ønsker jeg at kunne sende direkte 1-til-1-beskeder og skrive i teamets gruppechat i den lukkede arbejdsapp samt selv styre mine notifikationer på fridage, så al arbejdskommunikation samles ét sted med en klar grænse mellem arbejde og fritid.

**Why this priority**: Wave 1 (`Must Have`) — required to fully retire WhatsApp while protecting employees' work-life balance on days off and supporting device notification pop-ups when opted in.

**Independent Test**: Send 1-to-1 and store group chat messages between two accounts and verify real-time delivery with zero private phone numbers exposed; enable day-off / group-chat mute in notification settings and confirm group-chat pop-up alerts are suppressed on days off while opted-in critical shift notifications still arrive.

**Acceptance Scenarios**:

1. **Givet** at jeg er logget ind i appen, **når** jeg sender en 1-til-1-besked til en kollega eller chefen eller skriver i butikkens gruppechat, **så** leveres beskeden i realtid inden for det lukkede arbejdsmiljø uden synlige private telefonnumre.
2. **Givet** at jeg åbner mine notifikationsindstillinger, **når** jeg tilpasser notifikationer (fx slår notifikationer fra for gruppechat eller aktiverer ro på fridage), **så** dæmpes valgte chatnotifikationer i min fritid, mens jeg selv kan vælge fortsat at modtage kritiske vagtopdateringer (fx ny vagtplan eller godkendt vagtbytte).

---

### User Story 15 — US-18: Aktivt stemple ind/ud, indsende afvigelser og se personlig timeoversigt (Priority: P1)

- **Epic & Traceability:** Epic 5 (`E5`) | Fase 3: *Tidsregistrering & Løngrundlag* (fjerner glemte ekstravagter og manglende løn) | BPMN TO-BE (Fase 3) | VPC Chef: J4, P5, PS4, PR5 | VPC Medarbejder: J5, P5, G4, PS4, PR4, GC4
- **User Story (DA):** Som butiksmedarbejder ønsker jeg aktivt at kunne stemple ind ved vagtstart og ud ved vagtslut i appen, indsende afvigelser (fx overarbejde eller tidligere fri) og have fuld indsigt i mine registrerede og godkendte timer på mobilen, så jeg er tryg ved altid at få den korrekte løn.

**Why this priority**: Wave 1 (`Must Have`) statutory requirement (Danish working-time registration law effective 1 July 2024) and direct solution to forgotten extra shifts and payroll distrust.

**Independent Test**: Clock in on a shift from mobile, verify a second simultaneous clock-in is blocked, clock out and verify worked duration is recorded; submit a deviation correction with a comment and verify status changes to *Afventer godkendelse* and appears accurately in the personal pay-period hours overview.

**Acceptance Scenarios**:

1. **Givet** at jeg møder ind på arbejde, **når** jeg trykker *Stempel ind* i appen, **så** registreres det præcise starttidspunkt på min igangværende vagt, og systemet forhindrer, at jeg kan være stemplet ind to gange samtidigt.
2. **Givet** at jeg er stemplet ind og afslutter min vagt, **når** jeg trykker *Stempel ud*, **så** beregnes og gemmes min faktiske arbejdstid automatisk i systemet til dokumentation efter tidsregistreringsloven.
3. **Givet** at min faktiske arbejdstid afviger fra planen (fx 30 minutters overarbejde ved travlhed, tidligere fri eller glemt udstempling), **når** jeg indsender en rettelsesanmodning med kommentar, **så** markeres registreringen med status *Afventer godkendelse* hos butikschefen.
4. **Givet** at jeg åbner min personlige timeoversigt på mobilen, **når** jeg vælger en lønperiode, **så** kan jeg tydeligt se samtlige registrerede timer, afvigelser og status (*Registreret* / *Afventer godkendelse* / *Godkendt* / *Returneret*).

---

### User Story 16 — US-19: Godkende faktiske timer/afvigelser og eksportere løngrundlag til salary.dk (Priority: P1)

- **Epic & Traceability:** Epic 5 (`E5`) | Fase 3: *Tidsregistrering & Løngrundlag* (eliminerer manuel optælling fra håndskrift og tastefejl i `salary.dk`) | BPMN TO-BE (Fase 3) | VPC Chef: J4, P1, P5, G1, G4, PS4, PR5, GC1, GC4 | VPC Medarbejder: P5, G4, PR4
- **User Story (DA):** Som butikschef ønsker jeg at kunne sammenholde planlagte og stemplede timer, godkende afvigelser og eksportere det samlede, godkendte løngrundlag som CSV/Excel-fil til salary.dk, så jeg overholder tidsregistreringsloven og sparer tid ved hvert månedsskifte.

**Why this priority**: Wave 1 (`Must Have`) end-to-end completion of the scheduling-to-payroll cycle — eliminates manual tallying errors at month-end and documents legal time-tracking approval.

**Independent Test**: Open the time-review screen for a pay period as *Butikschef*, inspect planned vs. clocked hours, deviations, and supplements side by side, approve/adjust entries and verify lock + audit trail, then click *Eksportér til salary.dk* and verify a complete structured file downloads in under 3 seconds.

**Acceptance Scenarios**:

1. **Givet** at der findes stemplede vagter og indsendte rettelsesanmodninger for en lønperiode, **når** jeg åbner timekontrollen, **så** vises planlagte timer, faktisk stemplede timer, eventuelle afvigelser med medarbejderkommentar samt relevante tillæg (aften, weekend, helligdag) side om side.
2. **Givet** at jeg gennemgår en afvigelse, **når** jeg godkender eller justerer og godkender registreringen, **så** låses timeregistreringen som godkendt med sporbar historik (hvem der godkendte og hvornår).
3. **Givet** at alle registreringer for den valgte lønperiode er godkendt, **når** jeg klikker *Eksportér til salary.dk*, **så** genereres og downloades en struktureret CSV- eller Excel-fil inden for 3 sekunder, som indeholder alle godkendte timer og tillæg pr. medarbejder.

---

### User Story 17 — US-08: Genbruge vagtskabeloner og følge normtimer og lønbudget (Priority: P2)

- **Epic & Traceability:** Epic 2 (`E2`) | Fase 3: *Vagtplan & Fjernstyring* | BPMN TO-BE (Fase 1) | VPC Chef: J1, J5, G2, G5, PS5, GC2, GC5
- **User Story (DA):** Som butikschef ønsker jeg at kunne oprette og kopiere faste vagtskabeloner samt se planlagte timer op mod medarbejdernes kontraktnormer og butikkens lønbudget, så jeg sparer planlægningstid og matcher bemandingen til spidsbelastninger inden for budgettet.

**Why this priority**: Wave 2 (`Should Have`) — major recurring time-saver and cost-control aid for the store manager once core Wave 1 scheduling and rule validation are in place.

**Independent Test**: Save or select an existing week/multi-week template as *Butikschef*, apply it to a new period in draft mode and confirm automatic rule/availability checks run immediately; add/edit shifts and verify live updates to each employee's planned vs. contracted hours and estimated wage costs (including supplements).

**Acceptance Scenarios**:

1. **Givet** at jeg har en eksisterende vagtuge eller gemt skabelon (fx 2- eller 4-ugers rul), **når** jeg kopierer den til en ny periode, **så** oprettes vagterne i kladdetilstand og gennemgår straks automatisk regel- og tilgængelighedskontrol.
2. **Givet** at jeg redigerer en vagtplan, **når** jeg tilføjer eller ændrer en vagt, **så** opdateres oversigten over hver medarbejders planlagte timer vs. kontraktnorm samt de samlede estimerede lønomkostninger (inkl. tillæg) for dagen/ugen/måneden i realtid.

---

### User Story 18 — US-09: Håndtere og godkende ferie- og fraværsønsker samlet (Priority: P2)

- **Epic & Traceability:** Epic 2 (`E2`) | Fase 3: *Vagtplan & Fjernstyring* | VPC Chef: J1, J3 | VPC Medarbejder: J4, G6, PS6
- **User Story (DA):** Som butikschef ønsker jeg et samlet fraværsoverblik, hvor jeg kan godkende eller afvise medarbejderes ferieønsker, så jeg undgår at for mange medarbejdere eller nøglepersoner holder ferie samtidig.

**Why this priority**: Wave 2 (`Should Have`) — provides dedicated multi-employee overlap visibility and formal approval locking on top of Wave 1 unavailability/vacation submission (`US-03`).

**Independent Test**: Submit overlapping vacation requests from multiple employees (including keyholders), open the consolidated absence calendar as *Butikschef*, approve one and reject another, and verify employee notifications and automatic scheduling lock on approved vacation dates.

**Acceptance Scenarios**:

1. **Givet** at en medarbejder har indsendt et ferieønske, **når** jeg åbner fraværskalenderen, **så** kan jeg se overlappende ferieønsker, godkendt ferie og sygemeldinger på tværs af hele teamet.
2. **Givet** at jeg godkender eller afviser et ferieønske, **når** beslutningen gemmes, **så** modtager medarbejderen en notifikation, og godkendt ferie låses automatisk i vagtplanlæggeren mod dobbeltbooking.

---

### User Story 19 — US-17: Digitale vagttjeklister og overleveringsnoter mellem vagter (Priority: P3)

- **Epic & Traceability:** Epic 4 (`E4`) | Fase 3: *Kommunikation & Vagtbytte* (ensartet drift på tværs af vagter) | VPC Chef: J8, G6, PS6, GC6 | VPC Medarbejder: J6, J7, G7, PS7, GC7
- **User Story (DA):** Som butiksmedarbejder ønsker jeg at kunne se og afkrydse åbne-/lukketjeklister knyttet til min vagttype samt læse og skrive overleveringsnoter til næste vagt, så daglige rutiner og vigtige kundeaftaler aldrig falder mellem to stole.

**Why this priority**: Wave 3 (`Could Have`) — valuable floor-operations enhancement for consistent opening/closing execution and shift handovers once Wave 1 and Wave 2 capabilities are complete.

**Independent Test**: Open an *Åbnevagt* or *Lukkevagt* as *Butiksmedarbejder*, check off checklist items and verify completion status is visible to the *Butikschef*, then add a handover note and confirm the next shift crew sees the note with author name and timestamp.

**Acceptance Scenarios**:

1. **Givet** at min vagt har en vagttype med tilknyttet tjekliste (fx *Åbnevagt* eller *Lukkevagt*), **når** jeg åbner vagten, **så** kan jeg afkrydse punkterne løbende, og status for afkrydsningen er synlig for butikschefen.
2. **Givet** at jeg skriver en kort besked i vagtens overleveringsnoter (fx om manglende byttepenge eller kundeafhentning), **når** næste vagthold åbner dagens vagt, **så** vises overleveringsnoten tydeligt med afsender og tidsstempel.

---

### Edge Cases

- **Cross-midnight / next-morning daily rest violation (`US-05`, `US-10`):** When an employee finishes a late shift (e.g., 20:30) and is assigned or attempts to claim an early shift the following morning (e.g., 09:00 = 12.5h rest valid vs. 07:00 = 10.5h rest invalid), the system evaluates rest across calendar-date boundaries and flags/blocks intervals strictly below 11 consecutive hours.
- **Competing claims or parallel swap requests on the same shift (`US-10`, `US-11`, `US-13`, `US-14`):** When multiple eligible colleagues bid on the same open/sick shift (or an employee has pending swap requests involving the same shift) and the store manager approves one, all competing pending requests for that shift are automatically cancelled (*Annulleret*) and affected colleagues receive explicit Danish feedback in both their swap overview and notification (*"Annulleret – vagten er overtaget af en anden kollega"*) so double-assignment can never occur.
- **Loss of required floor competency through swap or sickness (`US-05`, `US-10`, `US-12`):** If the only *Åbne-/lukkeansvarlig* on duty reports sick or attempts to hand over their shift to a colleague lacking *Åbne-/lukkeansvarlig* (or if a swap would leave a *Nyansat* alone on the store floor), the system prevents unqualified self-service takeover and immediately flags the competency gap for the store manager.
- **Forgotten clock-out or unscheduled extra work (`US-18`, `US-19`):** If an employee forgets to clock out at the end of a shift and attempts to clock in on a subsequent shift, the system prevents two simultaneous open clock-ins, prompts the employee to submit a deviation correction with actual end time and comment on the unclosed entry, and routes it to manager approval. Employees called in for an unscheduled urgent shift can also log/submit time linked to manager review.
- **Employee deactivation with active sessions, future shifts, and calendar sync (`US-01`, `US-07`):** When a store manager deactivates an employee who is currently signed in or holds an open WebSocket connection, active future shifts, or pending swap requests, all revocation, cancellation, shift-unassignment, historical-retention, and last-*Butikschef* `409 Conflict` guards defined in `FR-003` execute atomically so subsequent HTTP, WebSocket, and `.ics` requests fail immediately (`< 1 second`).
- **Submission race at unavailability deadline (`US-03`):** If an employee opens the unavailability screen before the deadline but submits after the deadline has passed, the system rejects the change and displays a clear Danish message instructing the employee to contact the store manager directly.
- **Unanswered swap request or unclaimed acute shift (`TM3` Fase 2):** If a targeted colleague does not respond before the swap request expires (or before shift start), the request closes automatically as expired without altering the published schedule; if an acute sick shift remains unclaimed up to shift start, the store manager sees it prominently as uncovered for manual action.
- **Payroll export attempted with unapproved deviations (`US-19`):** If a store manager attempts to export payroll for a period that still contains open clock-ins (*Registreret*), pending *Afventer godkendelse* entries, or unresubmitted *Returneret* entries, the system hard-blocks the export and lists every unresolved item with employee name, local date / `clock_in_at`, status, and a clear Danish reason so incomplete or unverified hours can never be exported.
- **Temporary connectivity interruption, database outage (`503`), or WebSocket disconnect (`TM2 › FURPS+`, `Constitution §V`):** If connectivity drops or the database is temporarily unreachable (`503 Service Unavailable`) while a user attempts to save a schedule change, send a message, approve a swap, or clock in/out, the system displays an understandable Danish error message (e.g., *"Systemet har midlertidigt mistet forbindelsen til databasen – prøv igen om lidt"*), preserves unsaved form input in browser memory, and disables in-flight submit controls (and uses idempotent handling on retries) to prevent silent data loss or accidental duplicate submissions. If a live WebSocket connection drops, the client shows a subtle Danish reconnecting indicator, automatically reconnects, and refreshes missed chat messages and notifications upon reconnection.

## Requirements *(mandatory)*

### Functional Requirements

#### Access, Employee Profiles & Privacy (`E1`)

- **FR-001**: System MUST allow a *Butikschef* to create, view, edit, and deactivate employee profiles containing full name, work email, system role (*Butikschef* or *Butiksmedarbejder*), contracted weekly hours, base hourly wage (changes to base hourly wage apply to unexported pay periods and `US-08` budget estimates only and MUST NOT retroactively alter already-exported pay-period totals), and **at least one** competency tag (*Åbne-/lukkeansvarlig*, *Erfaren*, or *Nyansat* — profiles with zero competencies MUST be rejected), generating a random one-time temporary password displayed **once** to the *Butikschef* on creation (and on manager-initiated password resets, valid until changed on first login, re-reset, or profile deactivation) without requiring an external email server (`US-01`).
- **FR-002**: System MUST authenticate active users into their personal work profile, require users signing in with a temporary password to choose a new personal password (minimum **8 characters**, non-whitespace, and distinct from the temporary password) before accessing any store features — blocking all other store views/endpoints (`403 PASSWORD_CHANGE_REQUIRED`, allowing only profile-status check, logout, and password-change) until the mandatory first-login password change is completed — and deny login to invalid credentials or deactivated profiles with a clear Danish error message (`US-01`, `US-02`).
- **FR-003**: When a *Butikschef* deactivates an employee profile, the system MUST immediately invalidate all active HTTP sessions, terminate active WebSocket connections, revoke their private `.ics` calendar subscription link, cancel (`Annulleret`) any pending swap/claim requests involving that employee, unassign their future shifts and flag them as *"Ikke dækket"* for the manager, while preserving all historical shifts, audit logs, and time-tracking records; the system MUST block deactivating the last remaining active *Butikschef* (`409 Conflict`). Furthermore, a *Butikschef* MUST be able to **reactivate** a deactivated employee profile (issuing a fresh temporary password if needed, or blocking if the email was already reused), **permanently delete** a deactivated profile that has zero historical shifts, time entries, overrides, or audit records (e.g. a mistake during onboarding), or **archive and release the email** on a deactivated profile that has historical records so the same work email can be re-created cleanly (`US-01`, `US-07`).
- **FR-004**: System MUST enforce strict role-based and resource-ownership access control across both REST endpoints and WebSocket channels — cleanly separating unauthenticated denials (`401` / WS `4401`) from insufficient-role or cross-employee ownership denials (`403` / WS `4403`, e.g., non-participants in 1-to-1 or assigned-shift chat threads) — ensuring *Butiksmedarbejder* users cannot access staff administration, manager approval actions, schedule publishing, or other employees' wage rates, personal time records, and private sick-leave notes (`sick_reports.note`) (`US-01`, `US-02`, `US-07`, `US-12`).
- **FR-005**: System MUST enforce GDPR data minimisation across every employee-visible surface (*Vagtoversigt*, contextual shift chat, store group chat / 1-to-1 chat, colleague swap suggestions, `.ics` calendar event descriptions, and open/sick shift cards) so private employee phone numbers, colleagues' base hourly wages, personal time records, and private sick-leave notes are never collected or exposed to peers (`US-01`, `US-02`, `US-12`, `US-16`).
- **FR-006**: System MUST present all user-facing screens, navigation labels, statuses, validation alerts, notifications, and exported headers in **Danish**, with measurable responsive ergonomics and baseline accessibility: employee workflows and mobile manager approvals MUST render without horizontal page scrolling down to `375px` viewport width, provide at least `44×44 px` touch targets on all interactive mobile controls, expose primary everyday employee actions (*Min vagtplan*, *Stempel ind/ud*, *Meld syg*) within 1–2 taps from the home/bottom navigation, maintain WCAG 2.1 AA text contrast (`>= 4.5:1`), visible keyboard focus indicators, semantic Danish form/`aria-label`s, non-colour-only cues (text labels + icons alongside colour for shift types, staffing gaps, and compliance warnings), a personal *Indstillinger* page focused on personal preferences (notifications & quiet mode plus light/dark appearance theme, keeping store opening-hour & shift-type administration restricted to *Butikschef*), and explicit Danish empty/zero-state messages across primary screens (e.g., *"Ingen udgivet vagtplan for denne periode endnu"*, *"Der er ingen ledige vagter i øjeblikket"*, *"Ingen ledige kolleger opfylder vagtens kompetence- og arbejdstidsregler"*, *"Ingen driftsopslag endnu"*, and *"Ingen registrerede timer i den valgte lønperiode"*), while manager planning and payroll-control views target tablet/desktop viewports (`>= 768px` / `>= 1024px`) (`TM2 › FURPS+`).

#### Shift Scheduling, Availability & Compliance Engine (`E2`)

- **FR-007**: System MUST allow a *Butikschef* to open a planning period (date range) with a submission deadline and automatically notify active employees of the deadline (`US-03`).
- **FR-008**: System MUST allow a *Butiksmedarbejder* to submit, edit, and withdraw unavailability intervals (`UTILGAENGELIGHED`) and vacation wishes (`FERIEOENSKE`) under *Fraværsanmodning* — both starting in status *Afventer* and triggering an immediate in-app/push notification to all active *Butikschef* users linking to *Fraværsanmodning* — prior to the planning period deadline (evaluated in `Europe/Copenhagen`), display them directly inside the manager's planning view, *Fraværsanmodning* approval queue, and consolidated absence calendar (with *Afventer* records surfaced as advisory warnings per `FR-011`), and lock employee self-service edits whenever the linked planning period or any overlapping planning period has passed its deadline, while still allowing a *Butikschef* to record agreed late changes on an employee's behalf (`US-03`, independently usable in Wave 1).
- **FR-009**: System MUST allow a *Butikschef* to create, edit, and delete shifts (date, start time, end time, break duration, colour-coded shift type always paired with its Danish text label — seeded with *Åbnevagt*, *Mellemvagt*, *Lukkevagt*, and *Vareopfyldning* — and assigned employee) in a visual *Kladde* (draft) schedule across day, week, and month views that remains invisible to employees and sends zero employee notifications until published (`US-04`).
- **FR-010**: System MUST highlight staffing gaps across all three planning views (day: exact uncovered time intervals; week: daily gap badges + shift-card indicators; month: compact per-day count/icon indicator with Danish tooltip) and visually differentiate three distinct gap types (each pairing colour with icon + Danish text): (1) zero-coverage intervals (*"Ikke dækket"*), (2) missing *Åbne-/lukkeansvarlig* opening/closing intervals (*"Mangler nøglebærer"*), and (3) sick-reported uncovered shifts (*"Sygemeldt – ikke dækket"*), whenever any interval within configured store opening hours (configurable per weekday by *Butikschef*, seeded as Mon–Fri 10:00–19:00, Sat–Sun 10:00–16:30, closed by default on Danish public holidays, *Grundlovsdag* 5 Jun, and *Juleaftensdag* 24 Dec via per-weekday `closed_on_public_holidays`, and open **10:00–14:00** on *Nytårsaftensdag* 31 Dec) lacks assigned, non-sick scheduled floor coverage (unassigned and sick-reported shifts count as uncovered). Recognised Danish public holidays (excluding abolished *Store Bededag*) are: *Nytårsdag* (1 Jan), *Skærtorsdag*, *Langfredag*, *Påskedag*, *2. Påskedag*, *Kristi Himmelfartsdag*, *Pinsedag*, *2. Pinsedag*, *1. Juledag* (25 Dec), *2. Juledag* (26 Dec), plus *Grundlovsdag* (5 Jun) and *Juleaftensdag* (24 Dec) treated as closed holidays. On closed weekdays or closed holidays (`closed_on_public_holidays = true`), no opening-hour staffing gaps are reported; on *Nytårsaftensdag* (31 Dec), staffing-gap and opening/closing keyholder rules apply to **10:00–14:00**; if a manager configures closed holidays as open (`closed_on_public_holidays = false`), staffing-gap and keyholder rules apply to that weekday's configured opening hours (`US-04`).
- **FR-011**: System MUST validate shift assignments and schedule changes in real time against all statutory Danish labour-law and store competency rules (`US-05`, `TM1`):
  1. Minimum **11 consecutive hours** of daily rest between consecutive workdays (non-overlapping shifts on the same local `Europe/Copenhagen` workday, such as back-to-back `10:00–14:30` and `14:30–19:00`, count as a single workday and are not blocked as `0h` rest, while 11 hours of rest MUST separate the end of a workday from the next workday's shift).
  2. Minimum **1 weekly day off** per 7-day period (no more than 6 consecutive working days).
  3. Maximum **48 working hours per week on average** evaluated across a **rolling 17-week (4-month) window** of net scheduled and worked hours (including overtime, excluding unpaid breaks; for any past shift with a closed time entry, the recorded time-entry net hours replace the planned shift hours to avoid double-counting, while unscheduled time entries and unclocked/future shifts are included). Boundary rules: (a) **newly hired employees** with fewer than 17 weeks of history always use a fixed divisor of **17 weeks** (pre-employment weeks count as 0 hours); (b) **approved vacation** (*Godkendt ferie*) is credited at the employee's contracted hours prorated across the vacation period (not 0 hours), and **sick leave** (*Sygemelding*) also keeps the sick-reported shift's scheduled net hours in the 17-week average (hourly sick leave is unpaid in BodyShift's `salary.dk` CSV export; salaried statutory leave such as *Barsel* is handled outside BodyShift directly in `salary.dk`); and (c) **DST transitions** evaluate the 17-week window by calendar days in `Europe/Copenhagen` local time using actual elapsed net hours (handling 23-hour spring-forward and 25-hour fall-back days rather than fixed UTC intervals).
  4. Mandatory **minimum 30-minute contiguous unpaid break** (a single uninterrupted break of at least 30 minutes, deducted from net working hours) included on any shift with gross duration (`end_time - start_time`) of **6 hours or longer (`>= 6 hours` / `>= 360 minutes`)**.
  5. No overlapping shifts (double-booking — **strictly non-overridable**, even by *Butikschef*) and no assignment conflicting with registered unavailability (`UTILGAENGELIGHED`, default blocking), approved vacation (`FERIEOENSKE` with status *Godkendt*, default blocking), or registered sick leave (default blocking). Pending vacation wishes (`FERIEOENSKE` with status *Afventer*) MUST surface as a non-blocking advisory warning (`WARNING`) so the *Butikschef* can see the wish while still saving or publishing the shift until the vacation is approved.
  6. Store opening (unbroken continuous coverage across the full first 30 minutes from configured opening time `[opens_at, opens_at + 30 min]`) and closing (unbroken continuous coverage across the full final 30 minutes until configured closing time `[closes_at - 30 min, closes_at]`) intervals on every open business day covered by at least one assigned, non-sick employee holding *Åbne-/lukkeansvarlig* (separate keyholders may cover opening and closing—e.g., an opener leaving mid-day once opening is covered while a closer covers closing—and seamless keyholder handoff within a window is valid; skipped on closed weekdays and closed Danish public holidays). Additionally, any employee assigned to a *Vareopfyldning* shift MUST hold *Åbne-/lukkeansvarlig* (whether on an open or closed day).
  7. Employees holding *Nyansat* (without *Erfaren* or *Åbne-/lukkeansvarlig* — where *Erfaren* or *Åbne-/lukkeansvarlig* supersedes *Nyansat* when a manager promotes an employee or multiple tags are present) MUST never be scheduled to work alone without at least one overlapping assigned, non-sick *Erfaren* or *Åbne-/lukkeansvarlig* colleague across every minute of the *Nyansat* shift. Supervision overlap is evaluated against the supervising colleague's full shift interval (`[starts_at, ends_at]`), so an unpaid break taken by the supervising colleague does not break supervision coverage (a *Nyansat* may mind the floor during the colleague's 30-minute break without requiring a second experienced colleague).
  8. Minimum **2 assigned, non-sick employees simultaneously on duty** (`MIN_STAFFING_2`) across every minute of configured store opening hours on open business days (blocked on publish unless overridden by *Butikschef*; surfaced live in draft planning).
  9. Shift-type time alignment (`SHIFT_TYPE_HOURS`): *Åbnevagt* shifts MUST start at or before configured store opening time (`<= opens_at`, with `09:45` / `15 min` before opening recommended as default) and cover store opening; *Lukkevagt* shifts MUST end at or after configured store closing time (`>= closes_at`, with `closes_at + 15 min` recommended as default) and cover store closing (blocked with concrete Danish rule text unless overridden by *Butikschef*).
- **FR-012**: System MUST block saving/publishing of shifts or schedules with unresolved rule or competency violations by default — always including the specific Danish violated rule reason(s) directly in the error payload (`detail` + `warnings`) — with day-level `KEYHOLDER_COVERAGE` and `MIN_STAFFING_2` during incremental *Kladde* editing and pending vacation/unavailability wishes (`AFVENTER`) surfaced as non-blocking advisory warnings, and `KEYHOLDER_COVERAGE` / `MIN_STAFFING_2` enforced as hard blocks on *Udgiv* (schedule publish), published-shift edits/deletions, and shift swaps/claims. Double-booking (overlapping shifts for the same employee) is **strictly non-overridable** (`can_override = false`); the manager must adjust the shift times instead. All other blocking rule/competency violations allow a *Butikschef* to perform an explicit emergency override by entering a mandatory written justification (`>= 5` characters) recorded in an immutable audit log (violated rule, timestamp, manager identity, justification). Whenever an **emergency override** or a **published-shift time change with less than 4 weeks' notice** (`< 28 days` before either the original or new shift start in `Europe/Copenhagen`) affects an assigned employee, the system MUST create a `shift_change_confirmation` record in status *Afventer medarbejder* (`AFVENTER_MEDARBEJDER`), display an *"Afventer accept"* indicator on the shift, and send an in-app `CRITICAL_SHIFT` acceptance request allowing the employee to click **Accepter** (`ACCEPTERET`, confirming the change and notifying *Butikschef*) or **Afvis** (`AFVIST`, with optional comment): declining an `EMERGENCY_OVERRIDE` unassigns the employee (`employee_id = NULL`, creating an *"Ikke dækket"* gap, cancelling pending swaps on the shift, and emitting a `.ics` `STATUS:CANCELLED` tombstone if published), while declining a `SHORT_NOTICE_EDIT` automatically reverts the shift's `starts_at`/`ends_at` to the prior published times (or unassigns as *"Ikke dækket"* if reverting would cause a double-booking) and sends an urgent notification to *Butikschef* (`US-05`, `US-11`).
- **FR-013**: System MUST allow a *Butikschef* to publish a validated (or explicitly overridden) draft schedule with one action, transitioning its status to *Udgivet* as the single source of truth for all staff and notifying affected employees on initial publication and any subsequent manager edits. Subsequent manager edits or deletions on an already *Udgivet* schedule apply immediately (after `FR-011`/`FR-012` compliance validation, updating `.ics` feeds with cancellation tombstones where appropriate, and creating an *Accepter*/*Afvis* `shift_change_confirmation` request per `FR-012` for time changes with `< 4 weeks` notice); deleting a shift with linked time entries or sick reports MUST be blocked (`409 Conflict`), and deleting or modifying any core shift field (`starts_at`, `ends_at`, `employee_id`, `shift_type_id`, or `break_minutes`) MUST automatically cancel (`Annulleret`) any pending swap/claim requests on that shift with notifications to the affected employees (`US-06`).
- **FR-014**: System MUST provide every *Butiksmedarbejder* with a streamlined *"Min vagtplan"* compact row-list view (rendering cleanly down to `375px` width with zero horizontal scrolling, `>= 44×44 px` touch targets, showing date, start/end time, break, shift type, compact checklist trigger, and direct inline *Stempel ind* / *Stempel ud* / finished status on today's shift, with row-tap linking into *Vagtoversigt*) and a real-time *"Vagtoversigt"* view of the published store schedule (defaulting to *"Kun mine vagter"* for staff with switching to colleagues or *"Alle i teamet"*, and *"Alle i teamet"* for *Butikschef*, opening full GDPR-safe shift details on click—co-workers, break, checklist, shift chat, *"Byt vagt"*, and *"Meld syg"*—while visually merging adjacent same-day non-sick shifts for the same employee into one combined daily time span and keeping underlying DB shift records separate) (`US-07`).
- **FR-015**: System MUST provide each employee with a private, revocable calendar synchronisation feed (and downloadable `.ics` calendar file) compatible with Apple Calendar and Google Calendar that automatically reflects published shifts, shift modifications, and approved swaps, and allow the employee to rotate/regenerate their secret calendar token at any time (immediately invalidating the prior subscription URL if link exposure is suspected) (`US-07`).
- **FR-016**: System MUST allow a *Butikschef* to save and copy multi-week shift templates or prior schedule weeks into a *Kladde* (draft) period — defaulting to **merge** (adding template shifts alongside existing draft shifts while immediately running rule/availability checks), and offering an explicit confirmation option to **replace** existing draft shifts in the target date range when the draft already contains shifts (never permitted on an *Udgivet* schedule). Any template shift referencing a deactivated employee MUST be created as unassigned (`employee_id = NULL`, surfaced as an *"Ikke dækket"* gap with a manager notice) rather than failing or assigning the deactivated employee. Live norm-hours vs. contracted hours and estimated wage costs (calculated using the same supplement, holiday, and normal-hours-first break-deduction rules as `FR-031`, covering `BUTIKSMEDARBEJDER` staff only and excluding `BUTIKSCHEF`) MUST live exclusively at the bottom of *Lønkontrol & eksport* below the time-entry approval table and CSV export (`US-08`, Wave 2).
- **FR-017**: System MUST provide a *Butikschef* with a consolidated, strictly read-only *Fraværskalender* overview showing overlapping unavailability records, vacation wishes, approved absences, and sick leave, while all *Butikschef* approvals or rejections (`GODKEND` / `AFVIS`) of **both** *Ferieønsker* and *Utilgængelighed* MUST take place in *Fraværsanmodning* (which displays a red circular pending-action count badge whenever registrations require manager attention) with employee notification and automatic booking lock on approved dates. If approving an absence request overlaps any of the employee's already-drafted or published shifts, the system MUST display the conflicting shifts in *Fraværsanmodning* and require *Butikschef* confirmation to unassign those shifts (turning them into *"Ikke dækket"* gaps, cancelling any pending swaps on them, emitting `.ics` cancellation tombstones, and notifying the employee on published shifts) before the approval can be saved (`US-09`, Wave 2).
- **FR-033 (Auto-Planlægger)**: System MUST allow a *Butikschef* to trigger deterministic automatic filling/generation of a *Kladde* schedule (`POST /api/v1/schedules/{schedule_id}/auto-fill`) for `BUTIKSMEDARBEJDER` staff (excluding `BUTIKSCHEF` as a floor worker by default) respecting configured store opening hours, Danish public holidays, minimum 2 staff simultaneously on duty (`MIN_STAFFING_2`), opening/closing keyholder coverage (`KEYHOLDER_COVERAGE`), *Nyansat* supervision (`NYANSAT_SUPERVISION`), approved unavailability/vacation, contracted weekly hours (prioritising full-time 37h staff primarily on weekdays and at most approx. every 3rd weekend), and all statutory labour-law rules (`FR-011`), returning the updated draft plus a clear Danish summary of created/assigned shifts and any dates that could not be fully covered (`US-04`, `US-05`, `US-08`).

#### Shift Swaps, Open Shifts & Acute Sickness (`E3`)

- **FR-018**: System MUST allow a *Butiksmedarbejder* on mobile to initiate a 1-to-1 shift swap, propose a direct shift handover, or post an upcoming published shift to *Ledige vagter* (sending an immediate in-app notification to eligible/free colleagues linking to `/vagtbytte`), and allow eligible colleagues to claim posted open shifts while clearly disabling/blocking ineligible colleagues with the exact Danish rule or competency reason (`US-10`).
- **FR-019**: System MUST automatically filter colleague suggestions and open-shift claim eligibility so only active employees who are free during the shift, leave all store competency requirements (`KEYHOLDER_COVERAGE` and `NYANSAT_SUPERVISION`) intact, and satisfy all labour-law rules in `FR-011` can be selected or claim directly (so when another *Åbne-/lukkeansvarlig* already covers store opening/closing, a non-keyholder colleague MAY swap/claim a duplicate *Åbnevagt*/*Lukkevagt* provided supervision and all other rules hold); for 1-to-1 shift swaps, all rules in `FR-011` MUST be validated for **both** employees on **both** exchanged shifts (`US-10`, `US-13`).
- **FR-020**: System MUST display live status tracking for incoming and outgoing swap/claim requests (*Afventer kollega* → *Afventer chefens godkendelse* → *Godkendt* / *Afvist* / *Udløbet* / *Annulleret*), automatically expire requests awaiting colleague response **24 hours** after creation or **2 hours** before shift start (whichever comes first, evaluated in `Europe/Copenhagen`) and requests awaiting *Butikschef* approval at shift start, allow requesters to cancel their own pending requests before manager decision, and keep the published schedule unchanged until the *Butikschef* approves (`US-10`, `US-14`).
- **FR-021**: System MUST present colleague-agreed swap requests and open-shift claims to the *Butikschef* with an immediate rule and competency compliance summary, and MUST atomically re-evaluate all 7 rules in `FR-011` at the exact moment of *Butikschef* approval (in addition to initial proposal/claim filtering in `FR-019`) to guard against interim schedule edits, sick reports, or approved absences — blocking approval if any new violation arises (with strictly non-overridable double-booking and optional logged emergency override for other rules per `FR-012`), or on approval/rejection automatically updating the published schedule, calendar feeds, competing pending requests, and employee notifications (`US-11`).
- **FR-022**: System MUST allow a *Butiksmedarbejder* to submit an acute sick report (with an optional short note) on one or more upcoming or in-progress scheduled shifts (before `ends_at`; past/ended shifts are rejected) after displaying a mandatory confirmation pop-up showing the affected shift(s) (*"Er du sikker på, at du vil sygemelde dig denne vagt …?"*). An employee-submitted sick report enters *Afventer chefens godkendelse* (`AFVENTER_CHEF`) and sends an urgent alert to the *Butikschef*, who MUST approve (or reject) the sick report before it becomes active and visible to the team; alternatively, the *Butikschef* may register an approved sick report directly after being contacted by the employee. Upon manager approval (or direct manager registration), the affected shift(s) are immediately marked sick-reported (`is_sick_reported = true`), removed from active floor coverage (triggering immediate re-evaluation of `FR-010` staffing gaps and `FR-011` keyholder and solo-*Nyansat* rules), recorded in the employee's absence overview, and **automatically released** per `FR-023`. If the *Butikschef* approves or rejects a sick report in error, the *Butikschef* may revert/change that decision within a **15-minute grace window** (provided no colleague takeover has already been approved); after 15 minutes, the decision is final (`US-12`).
- **FR-023**: System MUST automatically release an approved (or manager-registered) sick-reported shift immediately upon approval into *Ledige vagter* labelled *"Ledig grundet Sygdom"* (without requiring a second manual release step), triggering an urgent notification exclusively to free, competency-qualified, rule-compliant colleagues; when **0** eligible colleagues qualify to take the released sick shift, the manager UI feedback pop-up MUST be shown as a red error/alert rather than a green success banner (`US-13`).

#### Contextual Shift Chat, Announcements, Messaging & Checklists (`E4`)

- **FR-024**: System MUST allow authorised users to open and post messages in a contextual chat thread bound to a specific shift, automatically displaying the shift's date, time window, and shift type: for open shifts (*Ledige vagter* / *Ledig grundet Sygdom*), all active store staff and *Butikschef* may view and post; for assigned shifts, access is scoped to the assigned employee, *Butikschef*, and colleagues involved in an active swap/handover request on that shift. In an open-shift thread, eligible colleagues may trigger *"Overtag"* directly into the manager-approved swap workflow, whereas for ineligible colleagues *"Overtag"* MUST appear disabled with the specific Danish rule or competency reason. Thread history remains readable to the involved participants (including the new assignee after an approved swap) and *Butikschef* after the shift is swapped or completed (as a read-only archive once the shift ends) (`US-14`).
- **FR-025**: System MUST provide a dedicated operations announcement board separate from daily chat where a *Butikschef* can publish announcements to all staff or specific competency groups, notify recipients, and track per-employee read receipts recorded when a targeted employee explicitly clicks *"Markér som læst"*. The *"Mangler at læse"* roster MUST count targeted employees who were active at publication time and remain currently active without a read receipt (excluding deactivated employees and employees created after publication from *"Mangler at læse"*), while any employee who clicks *"Markér som læst"* (including employees created after publication and preserved historical receipts of deactivated employees) appears under *"Læst"* (`US-15`).
- **FR-026**: System MUST support real-time 1-to-1 direct messages and store-wide group chat within the closed work environment without exposing private phone numbers, display per-message read/delivery receipts (*Leveret* / *Læst*), highlight unread/pending items with red circular count badges across navigation menus (*Chat*, *Opslagstavle*, *Ledige vagter & bytte*, *Fraværsanmodning*, *Min vagtplan*, and *Lønkontrol & eksport*), and automatically mark corresponding chat notifications as read when the user opens chat/reads the thread so the in-app notification bell counter stays synchronised (`US-16`).
- **FR-027**: System MUST allow each user to configure notification preferences (muting group chat and enabling quiet mode on days off — defined as any `Europe/Copenhagen` calendar date on which the employee has zero active, non-sick published shifts — while **critical shift alerts MUST remain permanently enabled and cannot be turned off**), provide a one-click **"Markér alt som læst"** action inside the in-app notification centre, bind device Web Push subscriptions strictly to the currently authenticated user (unbinding on logout and re-binding on user switch on shared browsers/phones), and deliver notifications both inside the app and as native device notification pop-ups even when the application is closed (when device permission is granted). When quiet mode on a day off (or group-chat mute) is active, device pop-ups for non-critical categories (`GROUP_CHAT`, `DIRECT_CHAT`, `TIME_AND_PAYROLL`) are suppressed, while critical categories (`CRITICAL_SHIFT`, `SWAP_AND_SICK`, `ANNOUNCEMENT`) always bypass quiet mode; all suppressed notifications MUST remain stored and accessible in the user's in-app notification centre (`US-16`).
- **FR-028**: System MUST allow *Butikschef* (and only *Butikschef*) to define/modify shift-type task checklist templates (e.g., *Åbnevagt*, *Lukkevagt*), allow *Butiksmedarbejder* users to view and check off items on their assigned shifts (completion status is operational/informational and visible to *Butikschef*, and MUST NOT block clock-out), and write/read timestamped handover notes visible to *Butikschef* and to subsequent shifts on the same business day as well as the next open business day's shift crew (skipping closed days/holidays) (`US-17`, Wave 3).

#### Digital Time Tracking, Deviations & Payroll Export (`E5`)

- **FR-029**: System MUST allow a *Butiksmedarbejder* to actively clock in at shift start — automatically binding today's scheduled shift without a manual shift picker and blocking regular employee clock-in whenever the employee has no scheduled shift today (while still permitting a *Butikschef* to approve or manually register emergency unscheduled work in *Lønkontrol*) — with status *Registreret* (inheriting the linked shift's planned unpaid `break_minutes` by default) and clock out at shift end, prevent simultaneous double clock-in, validate that `0 <= break_minutes < actual clocked gross minutes` (so net working time can never be negative), automatically reset `break_minutes` to `0` on clock-out if a linked shift planned `>= 6 hours` actually clocks out under `6 hours` (unless the employee explicitly provides break minutes), keep `0` minutes and flag a warning in the manager's time-control view when a linked shift planned `< 6 hours` clocks `>= 6 hours` without a break, automatically compute and persist actual worked time (deducting unpaid breaks) for statutory documentation, and automatically transition the entry to *Godkendt* (with system-recorded approval timestamp) on clock-out when both actual start and end times are within ±5 minutes of the planned shift; entries deviating beyond ±5 minutes or manager-recorded unscheduled entries MUST enter *Afventer godkendelse* (`US-18`).
- **FR-030**: System MUST allow a *Butiksmedarbejder* to submit a time-deviation correction request (e.g., overtime, early departure, or missed clock-out) with an explanatory comment marked *Afventer godkendelse* (including on auto-approved entries prior to payroll export lock and on entries returned by the manager as *Returneret*, while manager-approved entries remain locked), and view all personal time entries, deviations, and statuses (*Registreret* / *Afventer godkendelse* / *Godkendt* / *Returneret*) per pay period on mobile (`US-18`).
- **FR-031**: System MUST provide a *Butikschef* with a date-grouped pay-period time-control view (defaulting to *Kræver kontrol* when unresolved items exist, hiding the 1-click *Godkend* action on already-approved `GODKENDT` / `AUTO_WITHIN_5M` entries while still permitting adjustment/return prior to payroll export) showing planned hours, actual clocked hours, deviation comments, and applicable supplements calculated minute-by-minute in `Europe/Copenhagen` local time across midnight and holiday boundaries using manager-configurable fixed DKK/hour rates (seeded as weekday after 18:00: `+29 kr./t`, Saturday after 15:00: `+52 kr./t`, and all day Sunday & Danish holidays as enumerated in `FR-010` — the 10 statutory holidays excluding abolished *Store Bededag*, plus *Grundlovsdag* 5 Jun, *Juleaftensdag* 24 Dec, and *Nytårsaftensdag* 31 Dec: `+58 kr./t`, with Sunday/holiday taking precedence over evening/Saturday rates; unpaid break minutes are deducted from normal non-supplement hours first, and only any remaining break minutes exceeding non-supplement hours are deducted from supplement windows, lowest rate first; current configured rates apply to all unexported pay periods and `US-08` wage estimates, while already-exported pay periods remain frozen in their `payroll_exports` snapshot) side by side, and lock approved/adjusted entries with an immutable audit record of approver and timestamp (`US-19`).
- **FR-032**: System MUST allow a *Butikschef* to generate and download within 3 seconds a `salary.dk`-compatible CSV file encoded as UTF-8 with BOM using semicolon (`;`) delimiters, Danish decimal commas, `ROUND_HALF_UP` 2-decimal precision, and Danish headers (`MedarbejderID;Navn;E-mail;Lønperiode;Normaltimer;Aftentimer;Lørdagstimer;Søn- og helligdagstimer;Timeløn (DKK);Tillæg (DKK);Bruttoløn (DKK)`) containing all approved hours and calculated supplements per employee for the selected pay period — **including** deactivated employees who have approved hours (`> 0`) in the period and **excluding** employees with `0` approved hours in the period — and MUST hard-block export (listing every unresolved item with employee name, local date / `clock_in_at`, status, and Danish reason) whenever open clock-ins (*Registreret*), pending *Afventer godkendelse* entries, or unresubmitted *Returneret* entries remain in that pay period. Exporting a pay period permanently locks all time entries in that period against further edits by employees and managers and persists an immutable CSV snapshot in `payroll_exports`, so re-downloading/re-exporting an already-exported period always returns the exact frozen historical totals regardless of later base-wage or supplement-rate edits (`US-19`).

### Key Entities *(include if feature involves data)*

- **Employee Profile**: Represents a store manager or store employee, including name, work email, role, active/deactivated status, initial password-change requirement flag, contracted weekly hours, base hourly wage, private calendar feed token, and assigned competency tags (*Åbne-/lukkeansvarlig*, *Erfaren*, *Nyansat*).
- **Planning Period**: A target scheduling window (start date, end date) with a deadline for employee unavailability/vacation submissions and lifecycle state.
- **Unavailability & Absence Record**: Captures employee-submitted unavailability intervals, vacation requests (with pending/approved/rejected status), and registered sick leave linked to shifts.
- **Schedule & Shift**: A schedule period (*Kladde* or *Udgivet*) containing shifts with date, start/end time, break duration, colour-coded shift type, assigned employee, and coverage/sick status.
- **Shift Template**: A reusable 1-, 2-, or 4-week pattern of shifts (*Wave 2*) that can be copied into a draft schedule period.
- **Compliance Warning, Override Audit Log & Shift Change Confirmation**: Records rule or competency violations evaluated on shifts/swaps, immutable audit entries whenever a *Butikschef* overrides a warning with a mandatory reason, and employee *Accepter*/*Afvis* confirmation requests triggered by emergency overrides or published-shift time edits with `< 4 weeks` notice.
- **Shift Swap & Open-Shift Request**: Tracks 1-to-1 swaps, direct handovers, and open/sick shift claims across states (*Afventer kollega*, *Afventer chefens godkendelse*, *Godkendt*, *Afvist*, *Udløbet*, *Annulleret*).
- **Chat Thread & Message**: Covers shift-linked contextual threads, 1-to-1 direct conversations, and store group chat messages with sender, timestamp, and optional shift takeover reference.
- **Operations Announcement & Read Receipt**: Official manager announcements targeted to all staff or competency groups, paired with per-recipient read timestamps.
- **Notification & Notification Preference**: User-targeted alerts (deadline, published/changed shift, swap request/outcome, acute sick shift, announcement, chat) and per-user quiet-mode/channel settings.
- **Shift Checklist & Handover Note**: Reusable checklist items attached to shift types with per-shift completion ticks, plus timestamped handover notes between consecutive shifts (*Wave 3*).
- **Time Entry, Deviation & Payroll Export**: Actual clock-in/clock-out timestamps linked to employee and shift, deviation correction requests, immutable manager approval records, calculated supplements, and exported pay-period snapshots for `salary.dk`.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: Both store employees on smartphones and the store manager on desktop/tablet can open schedules, load chat threads, and see real-time compliance check results in **under 2 seconds** (end-to-end p95 under normal store load: 1 store, 5–25 active staff, up to ~200 shifts/month, ~5 concurrent users) (`TM2 › FURPS+`).
- **SC-002**: Generating and downloading the approved pay-period payroll export file for `salary.dk` completes in **under 3 seconds** (p95 from click/request to completed CSV download under normal store load) (`US-19`, `TM2 › FURPS+`).
- **SC-003**: **100 %** of shift assignments, schedule publications, and shift-swap approvals violating daily 11-hour rest, weekly day off, 48-hour 4-month average, >=6-hour shift break, approved absence, *Åbne-/lukkeansvarlig* coverage, or solo-*Nyansat* restrictions are automatically blocked unless explicitly overridden by a *Butikschef* with a logged written justification (`US-05`, `US-10`, `US-11`).
- **SC-004**: **100 %** of published schedules, manager shift edits, and approved shift swaps appear identically and immediately across *"Min vagtplan"*, *"Vagtoversigt"*, and the served `.ics` calendar feed endpoint without manual re-entry (external calendar apps such as Apple Calendar and Google Calendar reflect updates on their provider's pull-based refresh schedule per Assumptions) (`US-06`, `US-07`, `US-11`).
- **SC-005**: **0** private employee phone numbers or personal wage rates are exposed to colleagues anywhere in the system, and **100 %** of deactivated employee accounts lose login, WebSocket, and private calendar access immediately (**within `< 1 second`** of deactivation commit for all subsequent requests) while retaining **100 %** of historical shift and time-tracking data (`US-01`, `US-02`, `US-07`).
- **SC-006**: A store manager familiar with the UI can review and approve/reject a pre-validated shift swap or release an acute sick-reported shift to qualified colleagues in **under 30 seconds** (measured from opening the request view to completed decision on desktop/tablet or mobile) (`US-11`, `US-13`).
- **SC-007**: Store employees familiar with the UI on mobile phones (`>= 375px` viewport) can complete everyday tasks — clocking in/out, reporting acute sickness, submitting unavailability, or initiating a shift swap — in **under 1 minute** (measured from authenticated home view to submitted action) without switching to external messaging apps (`US-03`, `US-10`, `US-12`, `US-18`).
- **SC-008**: **100 %** of recorded working hours, submitted deviations, and manager time approvals preserve a complete, auditable trail (planned time, clocked time, approved time, approver, and timestamp) satisfying Danish working-time registration requirements (`US-18`, `US-19`).

## Assumptions

### Confirmed Domain & Operational Rules

- **Workforce age & store scope (`TM1`, `TM3`, `TD`):** All employees in the store are aged **18 or older** (full-time at 37 hours/week or part-time with individual weekly contract norms), and BodyShift operates for **one independent The Body Shop store** (~5–25 staff members). Youth-worker rules for under-18 staff and multi-store management are out of scope.
- **Canonical store timezone:** All store operating hours, shift boundaries, unavailability submission deadlines, swap-request expiry timers (24h / 2h before shift start), labour-law date and rest evaluations, pay-period boundaries, and supplement time cutoffs (18:00 / 15:00 / midnight) are evaluated in Danish local store time (`Europe/Copenhagen`, including CET/CEST daylight-saving transitions).
- **Confirmed `OQ-1`–`OQ-3` operating & payroll parameters (confirmed 2026-11-30):** All binding numeric rules for Danish labour-law/competency calculations (`OQ-1`), configurable store opening hours, shift types, post-deadline unavailability locking, and swap expiry (`OQ-2`), and calendar-month pay periods, supplement rates, and UTF-8 BOM `salary.dk` CSV formatting (`OQ-3`) are authoritatively specified in `FR-008`–`FR-012`, `FR-020`, `FR-029`, `FR-031`, and `FR-032` above (avoiding duplicate definitions).
- **Device notifications & calendar sync boundaries:**
  - Employees who install BodyShift to their smartphone home screen and grant notification permission receive native device pop-up notifications even when the app is closed; users who decline device permission still receive all notifications inside the app.
  - Private calendar synchronisation uses a standard subscription calendar link so both Apple Calendar and Google Calendar stay updated automatically; external calendar refresh frequency is governed by the user's calendar provider.

### Explicit Out-of-Scope Boundaries

- Multi-store / franchise chain management and headquarters inventory/POS integration.
- Under-18 youth employment labour rules.
- Direct two-way payroll transmission into `salary.dk` (integration boundary is the structured export file uploaded by the store manager, matching `TM3` Fase 3).
- External BI / Tableau analytics dashboards (`TD`).
