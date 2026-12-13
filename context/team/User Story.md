
### Opdateret overblik: Epics, prioritering og dobbelt VPC-sporbarhed

|Epic|Stories|MoSCoW-fordeling|Primær Fase 3 Pain-klynge|VPC (Butikschef)|VPC (Medarbejder)|
|---|---|---|---|---|---|
|**E1: Adgang, profiler & kompetencer**|US-01 til US-02|2 Must|Kommunikation & Vagtbytte; Lovkrav & Kompetencekontrol|PS1, PR2, GC1|J3, P4, G2, PR1, GC2|
|**E2: Vagtplanlægning & regelkontrol**|US-03 til US-09|5 Must, 2 Should|Vagtplan & Fjernstyring; Lovkrav & Kompetencekontrol|PS1, PS2, PS5, PR1, PR3, GC2, GC3, GC5|J1, J4, J6, P3, P7, G1, G5, G6, PS1, PS5, PS6, PR3, PR6, GC1, GC5, GC6|
|**E3: Vagtbytte, ledige vagter & akut sygdom**|US-10 til US-13|4 Must|Kommunikation & Vagtbytte; Lovkrav & Kompetencekontrol|PS2, PS3, PR1, PR3, PR4, GC2, GC3|J2, J4, J6, P2, P6, G3, G6, PS3, PS6, PR2, PR5, GC3, GC6|
|**E4: Kommunikation, vagtchat & drift**|US-14 til US-17|3 Must, 1 Could|Kommunikation & Vagtbytte|PS6, PR2, PR6, GC6|J2, J3, J6, J7, P1, P2, P4, G2, G7, PS2, PS7, PR1, PR2, GC2, GC7|
|**E5: Tidsregistrering & løngrundlag**|US-18 til US-19|2 Must|Tidsregistrering & Løngrundlag|PS4, PR5, GC1, GC4|J5, P5, G4, PS4, PR4, GC4|

_Fordeling efter krydstjek: **16 Must Have (MVP)**, **2 Should Have** og **1 Could Have**._

### Epic 1: Brugeradgang, medarbejderprofiler & kompetencer (GDPR)

#### US-01: Administrere medarbejderprofiler, normtimer og kompetencer

- **Prioritet:** Must Have (MVP)
    
- **Sporbarhed:** Fase 3: _Lovkrav & Kompetencekontrol_ + _Kommunikation & Vagtbytte_ (GDPR for fratrådte) | VPC Chef: J2, J3, P2, PS1, PR2, GC1 | VPC Medarbejder: P4, PR1
    
- **User Story:** Som butikschef ønsker jeg at kunne oprette, redigere og deaktivere medarbejderprofiler med kontraktnorm, lønsats og kompetencer (herunder åbne-/lukkeansvarlig, erfaren og nyansat), så adgang styres sikkert og systemet kender teamets kvalifikationer ved planlægning.
    
- **Acceptkriterier (Confirmation):**
    
    - **Givet** at jeg er logget ind som butikschef, **når** jeg opretter en medarbejder med navn, e-mail, rolle, kontraktnorm, timeløn og kompetencemærkater (_Åbne-/lukkeansvarlig_, _Erfaren_, _Nyansat_), **så** gemmes profilen og medarbejderen kan inviteres til systemet uden deling af private telefonnumre.
        
    - **Givet** at en medarbejder stopper i butikken, **når** jeg deaktiverer profilen, **så** spærres brugerens adgang øjeblikkeligt, mens historiske vagt- og tidsdata bevares af hensyn til lovpligtig dokumentation.
        
    - **Givet** at en medarbejder ikke har rollen butikschef, **når** vedkommende forsøger at tilgå personaleadministrationen, **så** afvises adgangen.
        

#### US-02: Sikker adgang til egen arbejdsprofil uden deling af privat telefonnummer

- **Prioritet:** Must Have (MVP)
    
- **Sporbarhed:** Fase 3: _Kommunikation & Vagtbytte_ (GDPR og adskillelse fra privat WhatsApp) | VPC Chef: P2, PS1, PR2 | VPC Medarbejder: J3, P4, G2, PR1, GC2
    
- **User Story:** Som butiksmedarbejder ønsker jeg at kunne logge sikkert ind på min personlige arbejdsprofil i systemet, så jeg har adgang til mine egne vagter, timer og beskeder i et lukket arbejdsmiljø uden at eksponere mit private telefonnummer.
    
- **Acceptkriterier (Confirmation):**
    
    - **Givet** at jeg har en aktiv medarbejderkonto, **når** jeg logger ind med korrekte legitimationsoplysninger, **så** får jeg adgang til medarbejderfunktionerne og mine egne personlige data (herunder egne timer), uden at mit private telefonnummer vises for kolleger.
        
    - **Givet** at jeg indtaster forkerte legitimationsoplysninger eller min konto er deaktiveret, **når** jeg forsøger at logge ind, **så** afvises adgangen med en klar fejlmeddelelse.
        

### Epic 2: Vagtplanlægning, utilgængelighed & automatisk regelkontrol

#### US-03: Indmelde utilgængelighed og ferieønsker inden deadline

- **Prioritet:** Must Have (MVP)
    
- **Sporbarhed:** Fase 3: _Vagtplan & Fjernstyring_ | BPMN TO-BE | VPC Chef: J1, PS5 | VPC Medarbejder: J4, G6, PS6, GC6
    
- **User Story:** Som butiksmedarbejder ønsker jeg nemt at kunne indmelde dage og tidsrum, hvor jeg er utilgængelig eller ønsker ferie inden planlægningsdeadlinen, så mine eksamener, fritidsaktiviteter og ferieønsker indgår direkte i vagtplanen uden rod i en gruppechat.
    
- **Acceptkriterier (Confirmation):**
    
    - **Givet** at butikschefen har åbnet en planlægningsperiode med en deadline, **når** perioden åbnes, **så** modtager jeg en notifikation med angivelse af deadlinen.
        
    - **Givet** at deadlinen ikke er overskredet, **når** jeg registrerer utilgængelighed eller et ferieønske for konkrete datoer/tidsrum i selvbetjeningen, **så** gemmes registreringen på min profil og vises direkte for butikschefen i planlægningsoversigten.
        
    - **Givet** at deadlinen er udløbet, **når** jeg forsøger at ændre utilgængelighed for perioden, **så** låses indmeldingen, og systemet oplyser, at ændringer skal aftales direkte med butikschefen.
        

#### US-04: Udarbejde og redigere vagtplan i kladdetilstand (inkl. fjernstyring)

- **Prioritet:** Must Have (MVP)
    
- **Sporbarhed:** Fase 3: _Vagtplan & Fjernstyring_ (eliminerer papirplan og afhængighed af fysisk tilstedeværelse fra Færøerne) | VPC Chef: J1, P3, PS1, PS5, PR3, GC2
    
- **User Story:** Som butikschef ønsker jeg at kunne oprette, ændre og slette vagter i en visuel kladdetilstand uafhængigt af min fysiske lokation, så jeg kan lægge hele bemandingskabalen færdig i ro og mag, før medarbejderne ser planen.
    
- **Acceptkriterier (Confirmation):**
    
    - **Givet** at jeg arbejder i en vagtplankladde (dag-, uge- eller månedsvisning), **når** jeg opretter, redigerer eller sletter en vagt med starttid, sluttid, pause, vagttype og medarbejder, **så** gemmes ændringen straks i kladden uden at sende notifikationer til medarbejderne.
        
    - **Givet** at en vagtplan har status _Kladde_, **når** en butiksmedarbejder åbner sin vagtplan, **så** er kladden ikke synlig for medarbejderen.
        
    - **Givet** at butikken har faste åbningstider, **når** der mangler bemanding i et tidsrum inden for åbningstiden, **så** markeres bemandingshullet tydeligt i planlægningsoversigten.
        

#### US-05: Automatisk realtidskontrol af arbejdstidsregler og kompetencer (med logget nød-override)

- **Prioritet:** Must Have (MVP)
    
- **Sporbarhed:** Fase 3: _Lovkrav & Kompetencekontrol_ | VPC Chef: J2, J3, J7, P1, P6, G1, G3, PS2, PR1, GC1, GC3 | VPC Medarbejder: P6, PR5
    
- **User Story:** Som butikschef ønsker jeg automatiske realtidsadvarsler, hvis en vagt bryder arbejdstidsregler, medarbejderens fravær eller kompetencekrav - med mulighed for dokumenteret tilsidesættelse i særlige nødstilfælde - så lovgivning og sikker bemanding overholdes uden at afhænge af min hukommelse.
    
- **Acceptkriterier (Confirmation):**
    
    - **Givet** at jeg tildeler en medarbejder en vagt, **når** vagten udløser brud på 11-timers daglig hvile, manglende ugentligt fridøgn (over 6 arbejdsdage i træk), overskridelse af 48-timers gennemsnittet over 4 måneder, manglende indlagt pause på vagter på 6 timer eller derover, dobbeltbooking eller godkendt fravær/utilgængelighed, **så** viser systemet straks en tydelig advarsel med angivelse af den præcise regel.
        
    - **Givet** at der planlægges bemanding på en dag, **når** åbning eller lukning mangler en medarbejder med kompetencen _Åbne-/lukkeansvarlig_, eller en medarbejder med mærkatet _Nyansat_ sættes til at arbejde alene, **så** viser systemet straks en kompetenceadvarsel.
        
    - **Givet** at der findes en aktiv regel- eller kompetenceadvarsel, **når** jeg forsøger at gemme eller udgive vagtplanen, **så** blokerer systemet som standard handlingen, indtil konflikten er løst.
        
    - **Givet** at der foreligger et særligt nødstilfælde med en aktiv advarsel, **når** jeg som butikschef aktivt vælger at tilsidesætte (_override_) advarslen og indtaster en obligatorisk begrundelse, **så** tillades handlingen, og både regelbrud, tidsstempel, ansvarlig chef og begrundelse gemmes i en sporbar log.
        

#### US-06: Udgive vagtplan som én fælles sandhedskilde (SSOT)

- **Prioritet:** Must Have (MVP)
    
- **Sporbarhed:** Fase 3: _Vagtplan & Fjernstyring_ (erstatter slørede billeder af papirplan) | VPC Chef: J1, P3, PS1, PR3 | VPC Medarbejder: P3, G1, PR3
    
- **User Story:** Som butikschef ønsker jeg at kunne godkende og udgive en færdig vagtplankladde med ét klik, så alle medarbejdere øjeblikkeligt får besked og altid ser den samme, 100 % opdaterede vagtplan.
    
- **Acceptkriterier (Confirmation):**
    
    - **Givet** at en vagtplankladde er uden uløste (ikke-tilsidesatte) regelkonflikter, **når** jeg udgiver planen, **så** ændres dens status til _Udgivet_ og bliver øjeblikkeligt synlig som den gældende version for alle berørte medarbejdere.
        
    - **Givet** at en vagtplan udgives eller en allerede udgivet vagt ændres af chefen, **når** opdateringen gemmes, **så** udsendes en automatisk notifikation til de berørte medarbejdere med tydelig angivelse af ændringen.
        

#### US-07: Se "Min vagtplan", Vagtoversigt og synkronisere med privat kalender _(Opdateret)_

- **Prioritet:** Must Have (MVP)
    
- **Sporbarhed:** Fase 3: _Vagtplan & Fjernstyring_ (slipper for forældede billeder og manuel kalenderindtastning) | BPMN TO-BE | VPC Medarbejder: J1, J3, J6, P3, P7, G1, G5, PS1, PS5, PR3, PR6, GC1, GC5
    
- **User Story:** Som butiksmedarbejder ønsker jeg et hurtigt, slanket mobiloverblik på _"Min vagtplan"_ med direkte stempel på dagens vagt, en uddybende _"Vagtoversigt"_ (med mine egne vagter først samt mulighed for at se kolleger og hele teamet) og automatisk synkronisering til min private kalender, så jeg altid har overblik uden at indtaste vagterne manuelt.
    
- **Acceptkriterier (Confirmation):**
    
    - **Givet** at der findes en udgivet vagtplan, **når** jeg åbner _"Min vagtplan"_ på mobilen, **så** vises mine vagter som kompakte, aflange kort med dato, start- og sluttid, pause, vagttype og tjekliste samt direkte _"Stempel ind"_ / _"Stempel ud"_ på dagens vagt, og klik på vagten åbner detaljerne i _Vagtoversigt_.
        
    - **Givet** at jeg vil se detaljer om vagten eller butikkens bemanding, **når** jeg skifter til _Vagtoversigt_, **så** vises mine egne vagter som udgangspunkt med filter til kolleger eller hele teamet i realtid, og klik på vagten viser kolleger, tjekliste, vagtchat samt evt. bytte/sygdom (uden adgang til kollegers private kontaktoplysninger eller løndata).
        
    - **Givet** at jeg har aktiveret kalendersynkronisering med min private mobilkalender (Apple/Google), **når** en ny vagtplan udgives, eller en af mine vagter ændres eller byttes væk, **så** oprettes, opdateres eller fjernes vagten automatisk i min private kalender.
        

#### US-08: Genbruge vagtskabeloner og følge normtimer og lønbudget

- **Prioritet:** Should Have
    
- **Sporbarhed:** Fase 3: _Vagtplan & Fjernstyring_ | VPC Chef: J1, J5, G2, G5, PS5, GC2, GC5
    
- **User Story:** Som butikschef ønsker jeg at kunne oprette og kopiere faste vagtskabeloner samt se planlagte timer op mod medarbejdernes kontraktnormer og butikkens lønbudget, så jeg sparer planlægningstid og matcher bemandingen til spidsbelastninger inden for budgettet.
    
- **Acceptkriterier (Confirmation):**
    
    - **Givet** at jeg har en eksisterende vagtuge eller gemt skabelon (fx 2- eller 4-ugers rul), **når** jeg kopierer den til en ny periode, **så** oprettes vagterne i kladdetilstand og gennemgår straks automatisk regel- og tilgængelighedskontrol.
        
    - **Givet** at jeg redigerer en vagtplan, **når** jeg tilføjer eller ændrer en vagt, **så** opdateres oversigten over hver medarbejders planlagte timer vs. kontraktnorm samt de samlede estimerede lønomkostninger (inkl. tillæg) for dagen/ugen/måneden i realtid.
        

#### US-09: Håndtere og godkende ferie- og fraværsønsker samlet

- **Prioritet:** Should Have
    
- **Sporbarhed:** Fase 3: _Vagtplan & Fjernstyring_ | VPC Chef: J1, J3 | VPC Medarbejder: J4, G6, PS6
    
- **User Story:** Som butikschef ønsker jeg et samlet fraværsoverblik, hvor jeg kan godkende eller afvise medarbejderes ferieønsker, så jeg undgår at for mange medarbejdere eller nøglepersoner holder ferie samtidig.
    
- **Acceptkriterier (Confirmation):**
    
    - **Givet** at en medarbejder har indsendt et ferieønske, **når** jeg åbner fraværskalenderen, **så** kan jeg se overlappende ferieønsker, godkendt ferie og sygemeldinger på tværs af hele teamet.
        
    - **Givet** at jeg godkender eller afviser et ferieønske, **når** beslutningen gemmes, **så** modtager medarbejderen en notifikation, og godkendt ferie låses automatisk i vagtplanlæggeren mod dobbeltbooking.
        

### Epic 3: Vagtbytte, ledige vagter & akut sygdomsdækning _(Terminologi opdateret)_

#### US-10: Bytte vagter, opslå og overtage ledige vagter med smarte kollegaforslag og statussporing _(Opdateret)_

- **Prioritet:** Must Have (MVP)
    
- **Sporbarhed:** Fase 3: _Kommunikation & Vagtbytte_ + _Lovkrav & Kompetencekontrol_ | VPC Chef: J3, PS2, PS3 | VPC Medarbejder: J2, J6, P2, P6, G3, PS3, PR2, PR5, GC3
    
- **User Story:** Som butiksmedarbejder ønsker jeg direkte fra mobilen at kunne bytte eller overdrage en vagt med smarte forslag til kvalificerede kolleger, opslå eller tage ledige ekstravagter og følge live status på mine anmodninger, så vagtbytter afklares hurtigt uden afslag og uden at drukne i en gruppechat.
    
- **Acceptkriterier (Confirmation):**
    
    - **Givet** at jeg har en kommende udgivet vagt, **når** jeg starter en direkte bytteanmodning (1-til-1 eller overdragelse) eller opslår vagten under _Ledige vagter_, **så** filtrerer og foreslår systemet kun kolleger, der har fri, har de påkrævede kompetencer (fx _Åbne-/lukkeansvarlig_) og ikke bryder arbejdstidsreglerne.
        
    - **Givet** at der findes opslåede ledige vagter (herunder vagter mærket _"Ledig grundet Sygdom"_), **når** jeg som kvalificeret og ledig medarbejder åbner oversigten _Ledige vagter_ og byder ind på en vagt, **så** sendes mit bud automatisk til butikschefens godkendelse - vagter jeg ikke lovligt eller kompetencemæssigt kan tage, kan ikke overtages direkte.
        
    - **Givet** at jeg har indgående eller udgående vagtbytteanmodninger, **når** jeg åbner min bytteoversigt, **så** kan jeg følge live status gennem hele forløbet (_Afventer kollega_ \rightarrow _Afventer chefens godkendelse_ \rightarrow _Godkendt / Afvist_), og vagtplanen ændres først ved chefens godkendelse.
        

#### US-11: Godkende eller afvise forhåndsvaliderede vagtbytter med ét klik

- **Prioritet:** Must Have (MVP)
    
- **Sporbarhed:** Fase 3: _Kommunikation & Vagtbytte_ + _Lovkrav & Kompetencekontrol_ | VPC Chef: J2, J3, P1, P3, G2, G3, PS2, PS3, PR1, PR3, GC2, GC3 | VPC Medarbejder: P2, P3, G3, PR2, PR3
    
- **User Story:** Som butikschef ønsker jeg at få forhåndsvaliderede vagtbytteanmodninger præsenteret med tydeligt regel- og kompetencetjek, så jeg kan godkende eller afvise med ét klik og få vagtplanen opdateret automatisk for alle.
    
- **Acceptkriterier (Confirmation):**
    
    - **Givet** at to medarbejdere er enige om et vagtbytte eller en medarbejder har budt ind på en ledig vagt, **når** jeg åbner anmodningen, **så** viser systemet øjeblikkeligt, om ændringen overholder alle arbejdstidsregler og kompetencekrav.
        
    - **Givet** at byttet overholder reglerne (eller jeg i et særligt nødstilfælde foretager en logget tilsidesættelse med begrundelse), **når** jeg klikker _Godkend_, **så** opdateres vagtplanen og den synkroniserede kalender automatisk for de berørte medarbejdere, og begge modtager en bekræftelsesnotifikation.
        
    - **Givet** at jeg klikker _Afvis_ på en bytteanmodning, **når** afvisningen gemmes, **så** forbliver den oprindelige vagtplan uændret, og begge medarbejdere får besked om afvisningen.
        

#### US-12: Melde akut sygdom direkte i appen

- **Prioritet:** Must Have (MVP)
    
- **Sporbarhed:** Fase 3: _Kommunikation & Vagtbytte_ | BPMN AS-IS | VPC Chef: J3, P4, PS3 | VPC Medarbejder: J4, G6, PS6, GC6
    
- **User Story:** Som butiksmedarbejder ønsker jeg hurtigt at kunne melde akut sygdom på en vagt med en kort note direkte i appen, så butikschefen straks får besked og kan igangsætte vagtdækning uden rod i en gruppechat.
    
- **Acceptkriterier (Confirmation):**
    
    - **Givet** at jeg har en planlagt vagt, **når** jeg registrerer en sygemelding med eventuel kort bemærkning i selvbetjeningen, **så** markeres vagten straks som sygemeldt i systemet, og butikschefen modtager en øjeblikkelig haste-notifikation.
        
    - **Givet** at en sygemelding er registreret, **når** jeg efterfølgende kigger i min vagt- og fraværsoversigt, **så** fremgår sygdommen tydeligt som registreret fravær.
        

#### US-13: Frigive akut sygemeldt vagt som "Ledig grundet Sygdom" med ét klik _(Terminologi opdateret)_

- **Prioritet:** Must Have (MVP)
    
- **Sporbarhed:** Fase 3: _Kommunikation & Vagtbytte_ + _Lovkrav & Kompetencekontrol_ | VPC Chef: J3, P4, G3, PS3, PR4, GC3 | VPC Medarbejder: J2, J6, PS3, GC3
    
- **User Story:** Som butikschef ønsker jeg med ét klik at kunne frigive en akut sygemeldt vagt som _"Ledig grundet Sygdom"_ til ledige, kvalificerede kolleger, så bemandingshuller i butikken lukkes hurtigt uden ventetid på gulvet.
    
- **Acceptkriterier (Confirmation):**
    
    - **Givet** at en medarbejder har meldt sig syg på en vagt, **når** jeg vælger _Frigiv akut vagt_, **så** vises vagten øjeblikkeligt under _Ledige vagter_ mærket _"Ledig grundet Sygdom"_, og der sendes en haste-notifikation til kolleger, der har fri, opfylder kompetencekravene og overholder arbejdstidsreglerne.
        
    - **Givet** at en kvalificeret kollega melder sig til den akutte vagt og jeg godkender tildelingen, **når** vagten tildeles, **så** opdateres vagtplanen for alle, og øvrige kolleger ser straks, at vagten er dækket.
        

### Epic 4: Intern kommunikation, kontekstbaseret vagtchat & driftsrutiner

#### US-14: Kontekstbaseret vagtchat direkte på den enkelte vagt _(Terminologi opdateret)_

- **Prioritet:** Must Have (MVP)
    
- **Sporbarhed:** Fase 3: _Kommunikation & Vagtbytte_ (vagtændringer drukner ikke i generel WhatsApp-snak) | VPC Chef: PS6, PR2 | VPC Medarbejder: J2, J6, P2, G3, PS2, PR2
    
- **User Story:** Som butiksmedarbejder ønsker jeg at kunne åbne og skrive i en chattråd direkte tilknyttet en konkret vagt med mulighed for at overtage vagten direkte fra chatten, så spørgsmål og vagtbytter altid har den rette dato, tid og rolle som kontekst.
    
- **Acceptkriterier (Confirmation):**
    
    - **Givet** at jeg ser en specifik vagt i vagtplanen eller under _Ledige vagter_, **når** jeg starter eller åbner vagtens chattråd og sender en besked, **så** vises beskeden med automatisk reference til vagtens dato, tidsrum og vagttype.
        
    - **Givet** at en vagt er opslået som ledig i en kontekstbaseret vagtchat, **når** en kvalificeret kollega klikker _"Overtag"_ direkte fra chatten, **så** oprettes en vagtbytteanmodning til regelkontrol og chefens godkendelse - aftalen ændrer først vagtplanen, når chefen godkender.
        

#### US-15: Dedikeret opslagstavle til officielle driftsbeskeder med læsekvittering _(Opdateret med medarbejder-tilgang)_

- **Prioritet:** Must Have (MVP)
    
- **Sporbarhed:** Fase 3: _Kommunikation & Vagtbytte_ (vigtig driftsinfo drukner ikke i daglig chat) | VPC Chef: J8, P7, G6, PS6, PR6, GC6 | VPC Medarbejder: J7, G7, PS2, GC7
    
- **User Story:** Som butikschef ønsker jeg en separat opslagstavle, hvor jeg kan udsende officielle driftsbeskeder til hele teamet eller udvalgte kompetencegrupper og se læsekvitteringer, så jeg ved, at vigtig information om kampagner, varelevering og åbningstider er nået frem.
    
- **Acceptkriterier (Confirmation):**
    
    - **Givet** at jeg er logget ind som butikschef, **når** jeg opretter et driftsopslag og vælger modtagergruppe (alle ansatte eller en kompetencegruppe som fx _Åbne-/lukkeansvarlige_), **så** publiceres opslaget på den dedikerede opslagstavle adskilt fra den daglige chat og udløser en notifikation.
        
    - **Givet** at et driftsopslag er publiceret, **når** en butiksmedarbejder åbner opslagstavlen og læser/bekræfter opslaget, **så** præsenteres opslaget overskueligt uden støj fra daglig chat, og en læsekvittering registreres automatisk, så butikschefen kan se præcis, hvem der har læst beskeden, og hvem der mangler.
        

#### US-16: Direkte beskeder, gruppechat og brugerstyrede notifikationer for fritidsro _(Løftet til Must Have)_

- **Prioritet:** **Must Have (MVP)** _(opprioriteret fra Should Have efter krydstjek mod VPC Medarbejder P1/G2/PS2/PR1/GC2)_
    
- **Sporbarhed:** Fase 3: _Kommunikation & Vagtbytte_ (respekt for fritid og fuld erstatning af privat WhatsApp) | VPC Chef: J6, P2, PR2 | VPC Medarbejder: J3, P1, P4, G2, PS2, PR1, GC2
    
- **User Story:** Som butiksmedarbejder ønsker jeg at kunne sende direkte 1-til-1-beskeder og skrive i teamets gruppechat i den lukkede arbejdsapp samt selv styre mine notifikationer på fridage, så al arbejdskommunikation samles ét sted med en klar grænse mellem arbejde og fritid.
    
- **Acceptkriterier (Confirmation):**
    
    - **Givet** at jeg er logget ind i appen, **når** jeg sender en 1-til-1-besked til en kollega eller chefen eller skriver i butikkens gruppechat, **så** leveres beskeden i realtid inden for det lukkede arbejdsmiljø uden synlige private telefonnumre.
        
    - **Givet** at jeg åbner mine notifikationsindstillinger, **når** jeg tilpasser notifikationer (fx slår notifikationer fra for gruppechat eller aktiverer ro på fridage), **så** dæmpes valgte chatnotifikationer i min fritid, mens jeg selv kan vælge fortsat at modtage kritiske vagtopdateringer (fx ny vagtplan eller godkendt vagtbytte).
        

#### US-17: Digitale vagttjeklister og overleveringsnoter mellem vagter

- **Prioritet:** Could Have
    
- **Sporbarhed:** Fase 3: _Kommunikation & Vagtbytte_ (ensartet drift på tværs af vagter) | VPC Chef: J8, G6, PS6, GC6 _(Nice to have)_ | VPC Medarbejder: J6, J7, G7, PS7, GC7 _(Nice to have)_
    
- **User Story:** Som butiksmedarbejder ønsker jeg at kunne se og afkrydse åbne-/lukketjeklister knyttet til min vagttype samt læse og skrive overleveringsnoter til næste vagt, så daglige rutiner og vigtige kundeaftaler aldrig falder mellem to stole.
    
- **Acceptkriterier (Confirmation):**
    
    - **Givet** at min vagt har en vagttype med tilknyttet tjekliste (fx _Åbnevagt_ eller _Lukkevagt_), **når** jeg åbner vagten, **så** kan jeg afkrydse punkterne løbende, og status for afkrydsningen er synlig for butikschefen.
        
    - **Givet** at jeg skriver en kort besked i vagtens overleveringsnoter (fx om manglende byttepenge eller kundeafhentning), **når** næste vagthold åbner dagens vagt, **så** vises overleveringsnoten tydeligt med afsender og tidsstempel.
        

### Epic 5: Digital tidsregistrering, afvigelser & løngrundlag

#### US-18: Aktivt stemple ind/ud, indsende afvigelser og se personlig timeoversigt _(Opdateret)_

- **Prioritet:** Must Have (MVP)
    
- **Sporbarhed:** Fase 3: _Tidsregistrering & Løngrundlag_ (fjerner glemte ekstravagter og manglende løn fra Observation 2) | VPC Chef: J4, P5, PS4, PR5 | VPC Medarbejder: J5, P5, G4, PS4, PR4, GC4
    
- **User Story:** Som butiksmedarbejder ønsker jeg aktivt at kunne stemple ind ved vagtstart og ud ved vagtslut i appen, indsende afvigelser (fx overarbejde eller tidligere fri) og have fuld indsigt i mine registrerede og godkendte timer på mobilen, så jeg er tryg ved altid at få den korrekte løn.
    
- **Acceptkriterier (Confirmation):**
    
    - **Givet** at jeg møder ind på arbejde, **når** jeg trykker _Stempel ind_ i appen, **så** registreres det præcise starttidspunkt på min igangværende vagt, og systemet forhindrer, at jeg kan være stemplet ind to gange samtidigt.
        
    - **Givet** at jeg er stemplet ind og afslutter min vagt, **når** jeg trykker _Stempel ud_, **så** beregnes og gemmes min faktiske arbejdstid automatisk i systemet til dokumentation efter tidsregistreringsloven.
        
    - **Givet** at min faktiske arbejdstid afviger fra planen (fx 30 minutters overarbejde ved travlhed, tidligere fri eller glemt udstempling), **når** jeg indsender en rettelsesanmodning med kommentar, **så** markeres registreringen med status _Afventer godkendelse_ hos butikschefen.
        
    - **Givet** at jeg åbner min personlige timeoversigt på mobilen, **når** jeg vælger en lønperiode, **så** kan jeg tydeligt se samtlige registrerede timer, afvigelser og status (_Registreret_ / _Afventer godkendelse_ / _Godkendt_).
        

#### US-19: Godkende faktiske timer/afvigelser og eksportere løngrundlag til salary.dk

- **Prioritet:** Must Have (MVP)
    
- **Sporbarhed:** Fase 3: _Tidsregistrering & Løngrundlag_ (eliminerer manuel optælling fra håndskrift og tastefejl i salary.dk) | VPC Chef: J4, P1, P5, G1, G4, PS4, PR5, GC1, GC4 | VPC Medarbejder: P5, G4, PR4
    
- **User Story:** Som butikschef ønsker jeg at kunne sammenholde planlagte og stemplede timer, godkende afvigelser og eksportere det samlede, godkendte løngrundlag som CSV/Excel-fil til salary.dk, så jeg overholder tidsregistreringsloven og sparer tid ved hvert månedsskifte.
    
- **Acceptkriterier (Confirmation):**
    
    - **Givet** at der findes stemplede vagter og indsendte rettelsesanmodninger for en lønperiode, **når** jeg åbner timekontrollen, **så** vises planlagte timer, faktisk stemplede timer, eventuelle afvigelser med medarbejderkommentar samt relevante tillæg (aften, weekend, helligdag) side om side.
        
    - **Givet** at jeg gennemgår en afvigelse, **når** jeg godkender eller justerer og godkender registreringen, **så** låses timeregistreringen som godkendt med sporbar historik (hvem der godkendte og hvornår).
        
    - **Givet** at alle registreringer for den valgte lønperiode er godkendt, **når** jeg klikker _Eksportér til salary.dk_, **så** genereres og downloades en struktureret CSV- eller Excel-fil inden for 3 sekunder, som indeholder alle godkendte timer og tillæg pr. medarbejder.
        

### Verificeret Fit-tjek: 100 % dækning af VPC (Butiksmedarbejdere)

|Element i VPC (Medarbejder)|Dækket af User Stories|Status|
|---|---|---|
|**J1 / G1 / PS1 / GC1** (_Min vagtplan & Vagtoversigt på mobil_)|US-07|Dækket (Must Have)|
|**J2 / G3 / PS3 / GC3** (_1-til-1 bytte, overdragelse, ledige vagter & live status_)|US-10, US-11, US-13, US-14|Dækket (Must Have)|
|**J3 / P1 / P4 / G2 / PR1 / GC2** (_Grænse ml. arbejde/fritid, ingen private numre, notifikationskontrol_)|US-01, US-02, US-16|Dækket (Must Have)|
|**J4 / G6 / PS6 / GC6** (_Fraværsanmodning, ferieønsker & akut sygemelding_)|US-03, US-09, US-12|Dækket (Must Have + Should)|
|**J5 / P5 / G4 / PS4 / PR4 / GC4** (_Stemple ind/ud, afvigelser inkl. overarbejde/tidligere fri & timeoversigt_)|US-18, US-19|Dækket (Must Have)|
|**J6** (_Fremstå som pålidelig og hjælpsom kollega_)|US-07, US-10, US-14, US-17|Dækket|
|**P2 / PR2** (_Vagtchat med "Overtag"-knap & statussporing_)|US-10, US-14|Dækket (Must Have)|
|**P3 / PR3** (_SSOT – altid opdateret vagtplan uden forældede fotos_)|US-06, US-07, US-11|Dækket (Must Have)|
|**P6 / PR5** (_Smarte kollegaforslag mod hviletid & kompetencer_)|US-05, US-10|Dækket (Must Have)|
|**P7 / G5 / PS5 / PR6 / GC5** (_Automatisk privat kalendersynk til Apple/Google_)|US-07|Dækket (Must Have)|
|**J7 / G7 / PS2 / PS7 / GC7** (_Driftsbeskeder, åbne-/lukketjeklister & overleveringsnoter_)|US-15 (Must), US-17 (Could)|Dækket|

### Globale ikke-funktionelle krav (FURPS+ / Definition of Done)

Tværgående tekniske og driftsmæssige kvalitetskrav gælder som **globale acceptkriterier** på tværs af alle 19 User Stories:

- **Sikkerhed & Compliance (GDPR / RBAC):** Al trafik krypteres, adgangskoder hashes sikkert, og ingen hemmeligheder (passwords, nøgler, tokens) må ligge i kildekode eller git-historik. Systemet skelner strengt mellem manglende autentificering (`401 Unauthorized`) og manglende rettigheder mellem butiksmedarbejder og butikschef (`403 Forbidden`).
    
- **Dataintegritet & Pålidelighed (Reliability):** Alle vagt-, chat- og tidsdata gemmes i én fælles relationel database (_Single Source of Truth_), data overlever genstart af containere, og der findes backup-/gendannelsesprocedure. Ved netværks- eller databaseudfald vises en forståelig fejlmeddelelse uden datatab.
    
- **Ydeevne (Performance):** Indlæsning af vagtplan, regelkontrol og chat/historik svarer på under 2 sekunder ved normal drift, og CSV/Excel-eksport på under 3 sekunder.
    
- **Brugervenlighed (Usability):** Responsivt design optimeret til både mobil (primær enhed for medarbejderne) og desktop/tablet (primær planlægningsenhed for butikschefen).
    
- **Drifts- og testbarhed (Supportability):** Applikationen kan bygges og startes reproducerbart via `docker compose up`, REST API'et dokumenteres opdateret (fx OpenAPI/Swagger), og hver User Story verificeres mod sine acceptkriterier i `converge`-fasen.
    
