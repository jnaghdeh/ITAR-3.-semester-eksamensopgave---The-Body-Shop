## Brugerrejser i Systemudvikling – Forberedelse & Nøglenoter

> [!abstract] Resumé & Relevans for Læringsmål
> Dette notat giver en udtømmende, metodisk og eksamensoptimeret gennemgang af brugerrejser (Customer/User Journey Mapping) inden for faget Systemudvikling på Erhvervsakademi København. Notatet adresserer direkte **Læringsmål A** (*"Anvende metoder og værktøjer til at designe og modellere en brugerrejse"*) og demonstrerer den afgørende kompetence i at **omsætte brugerrejsens indsigter og smertepunkter til forretningsprocesser, konkrete IT-krav (User Stories og Use Cases) samt domænemodeller**. Notatet dækker den fulde livscyklus fra problemformulering (Fase 0) over empirisk dataindsamling (Fase 1), systematisk tidslinjekortlægning (Fase 2), mønsteranalyse via affinity diagrams (Fase 3), forbedringsforslag (Fase 4) til endelig formidling (Fase 5).

---

### Nøglebegreber & Definitioner

* **Brugerrejse (User Journey / Customer Journey)** : En kronologisk kortlægning og visualisering af det samlede forløb, en bruger gennemgår for at opnå et specifikt mål. Rejsen er en metafor, der flytter fokus fra blot destinationen (resultatet) til hele forløbet og belyser brugerens faktiske handlinger, praktiske gøremål, tanker, forventninger og personlige følelser. I offentlige eller sundhedsfaglige kontekster betegnes dette synonymt som en *borgerrejse* eller *patientrejse*.
* **Touchpoints (Kontaktpunkter)** : Ethvert punkt på tidslinjen, hvor brugeren interagerer med eller modtager information og signaler fra organisationen eller dens systemer. Kan være digitale (hjemmeside, app, SMS, e-mail), fysiske (skiltning, billetter, adgangsporte) eller interpersonelle (kundeservice, kontrollør, ekspedient).
* **Pains (Smertepunkter / Lavpunkter)** : De specifikke steder i forløbet, hvor det "gør mest ondt" på brugeren — dvs. hvor negative følelser, frustrationer, tidsspild, forvirring eller systembarrierer topper.
* **Gains (Opture / Højdepunkter)** : De punkter på rejsen, hvor brugeren oplever succes, lettelse, glæde eller merværdi ("vinder"), og hvor forventningerne indfries eller overgås.
* **Moments of Truth (Sandhedens Øjeblikke)** : Kritiske touchpoints, som vejer uforholdsmæssigt tungt for brugerens samlede helhedsindtryk. Det er ofte det afgørende punkt, hvor brugeren enten etablerer varig tillid til systemet/virksomheden eller definitivt opgiver og fravælger løsningen.
* **Udefra-ind perspektiv (Outside-In)** : Metodisk tilgang, hvor processer og systemer analyseres med udgangspunkt i brugerens reelle oplevelser, behov og kontekst, i modsætning til det klassiske *indefra-ud perspektiv*, hvor organisationen udelukkende betragter arbejdsgange ud fra interne administrative strukturer, tekniske databaser eller afdelingssiloer.
* **Persona & Personahypotese** : En fiktiv, men researchbaseret arketype af en brugertype, som beskriver livsomstændigheder, dagligdag, mål, adfærd og behov. I de tidlige faser opstilles *personahypoteser* (Lean Personas), som senere valideres og korrigeres gennem empiriske undersøgelser.
* **Før-, Under- og Efter-faser** : Den tidsmæssige opdeling af brugerens oplevelse. Brugerens rejse starter næsten altid længe før den direkte kontakt med kodesystemet (f.eks. søgning, forventningsdannelse og transport) og slutter længe efter (f.eks. kvittering, efterbehandling, klager eller genbesøg).
* **Affinity Diagram (Slægtskabsdiagram)** : En analytisk metode til kvalitativ datasyntese, hvor observationer, citater og post-its fra flere brugerrejser grupperes i meningsfulde klynger for at afdække tværgående mønstre og systemiske rodårsager.

---

### Dybdegående Gennemgang

#### Brugerrejsens Placering i Systemudviklingsprocessen

I moderne softwareudvikling placerer brugerrejsen sig i den helt tidlige opdagelses- og analysefase. Før der kan udarbejdes tekniske arkitekturdiagrammer eller skrives kildekode, er det nødvendigt at forstå det virkelige problem i dets menneskelige og organisatoriske kontekst.

Følgende procesdiagram illustrerer, hvordan brugerrejsen danner fundamentet for kravspecifikationen:

```mermaid
flowchart LR
    A[Reelt Behov / Forretningsproblem] --> B[Brugerrejse: Kortlægning & Pains/Gains]
    B --> C[Kravstilling: User Stories & Use Cases]
    C --> D[Domænemodel: Forretningsbegreber]
    D --> E[Klassediagram & Arkitektur]
    E --> F[AI / Spec-Driven Implementering]
    F --> G[Verifikation & Validering: Test]
    G --> H[Ibrugtagning & Drift: Operations]
```

> [!tip] Underviserens fokus: Brobygningen til IT-krav
> Til eksamen er det ikke nok at præsentere en flot planche over en brugerrejse. Det centrale bedømmelseskriterium i Systemudvikling er jeres evne til at **argumentere for overgangen fra brugerrejse til IT-artefakter**:
> 1. Hvordan transformerer I en identificeret *pain* til en funktionel *User Story* (`As a... I want... so that...`) eller en struktureret *Use Case*?
> 2. Hvilke ikke-funktionelle krav (ydeevne, brugervenlighed, oppetid) udspringer direkte af brugerens forventninger i de kritiske *Moments of Truth*?
> 3. Hvilke forretningsbegreber fra brugerens sprog i tidslinjen skal løftes direkte over i systemets *domænemodel*?

---

#### Den Udvidede 6-Fase Model (Fase 0 til Fase 5)

Pensumlitteraturen fastlægger fire primære faser (Research, Kortlægning, Analyse og Forbedring). I undervisningen udvides denne ramme systematisk med **Fase 0** (Afgrænsning & Hypoteser) og **Fase 5** (Grafisk Formidling), hvilket giver en komplet 6-faset model:

| Fase | Navn | Nøgleaktiviteter | Vigtigste Output |
| :--- | :--- | :--- | :--- |
| **Fase 0** | **Scope & Afgrænsning** | Problemdefinition (Fase 0a), målgruppevalg og personahypoteser (Fase 0b). | Problemformulering, Lean Personas, afgrænset fokusområde. |
| **Fase 1** | **Research & Forberedelse** | Desk research, valg af empirisk metode, rekruttering og udarbejdelse af interviewguide. | Interviewguide (5 dele), baggrundsdata, informantkontrakt/samtykke. |
| **Fase 2** | **Kortlægning af Rejsen** | Gennemførelse af kvalitative interviews, visuel tidslinje, registrering af touchpoints. | Rå tidslinje med post-its, markerede pains (krydser) og gains (hjerter). |
| **Fase 3** | **Analyse & Syntese** | Sortering af data på tværs af informanter, Affinity Diagram, mønstergenkendelse. | Tematiske klynger, identificerede *Moments of Truth*, systemiske rodårsager. |
| **Fase 4** | **Forbedring & Anbefalinger** | Idégenerering, workshops, prioritering af tiltag, formulering af løsningsforslag. | Idékatalog, handlingsorienterede anbefalinger, grundlag for kravspecifikation. |
| **Fase 5** | **Præsentation & Formidling** | Grafisk syntese, layout, kobling mellem personas, empiri og anbefalinger. | Professionel brugerrejse-artefakt klar til interessenter og eksamen. |

---

#### Fase 0: Scope, Problemdefinition og Personaer

Enhver succesfuld brugerrejse starter med en skarp afgrænsning, så undersøgelsen ikke drukner i for store eller diffuse problemstillinger:

* **Fase 0a – Hvilket problem vil vi udforske?** Identificér et specifikt friktionspunkt. I stedet for generelt at undersøge "et helt billetsystem", afgrænses undersøgelsen til konkrete udfordringer såsom:
  * Digital onboarding for førstegangsbrugere.
  * Hændelser hvor brugeren glemmer at tjekke ud.
  * Brugere med særlige behov eller funktionsnedsættelser.
  * Optankning eller administration af betalingsmidler under tidspres.
* **Fase 0b – Hvem er det et problem for?**
  * Hvor stor er målgruppen, og hvad kendetegner deres adfærd?
  * Opstil **personahypoteser** (Lean Personas): Hvilke mål, forudsætninger og barrierer antager vi, at målgruppen har?
  * Formulér en valideringsstrategi: Hvilke empiriske spørgsmål skal afkræfte eller bekræfte hypoteserne?

> [!todo] 🖼️ Screenshot: Faseoversigt (Fase 0–5)
> **Kernebudskab:** Viser den udvidede systemudviklingsmodel, hvor de 4 klassiske bogfaser indrammes af problem/persona-afgrænsning (Fase 0) og grafisk præsentation (Fase 5).
> **Placering i kilde:** *Lec2 - sys ud - Brugerrejser_lecture_E2026.pdf*, slide 8.

---

#### Fase 1: Informationsindsamling & Researchmetoder

For at kortlægge brugerens faktiske rejse udefra-ind skal der indsamles kvalitativ empiri. Valget af metode afhænger af projektets kompleksitet og ressourcer:

1. **Desk Research**:
   * Afdækning af eksisterende materiale, dokumenter, brugeranmeldelser på nettet, supportlogs eller tidligere rapporter. Skaber det nødvendige vidensfundament inden mødet med brugerne.
2. **Kvalitativt Brugerrejseinterview**:
   * Den primære og mest givende metode. Giver adgang til informantens "indre liv" (tanker, overvejelser, håb og frustrationer).
3. **Observation (Passiv eller Aktiv)**:
   * **Metodisk fordel**: Løser et velkendt problem ved interviews, hvor informanter ubevidst giver en idealiseret eller rationaliseret version af deres handlinger. Observation afslører faktiske arbejdsgange, tøven og fysiske barrierer i omgivelserne.
4. **Etnoraid (Intercept Interviews)**:
   * Korte interviewsessioner, hvor informanter kontaktes umiddelbart efter, at de har gennemført et forløb eller forladt en lokation (f.eks. på en togstation eller ved udgangen fra en borgerservice). Giver frisk hukommelse og mange hurtige datainput.
5. **Service Safari ("Tag selv på rejsen")**:
   * Udvikleren/researcheren gennemlever selv brugerens rejse fra start til slut og dokumenterer egne oplevelser og friktionspunkter undervejs.
   * > [!warning] Faldgrube ved Service Safari
     > Data fra en Service Safari kan være stærkt farvet af jeres egen forhåndsviden som IT-faglige eller udviklere. I tænker sjældent som en uerfaren førstegangsbruger og kan overse usability-problemer, som rammer den reelle målgruppe.
6. **Spørgeskemaer (Surveys)**:
   * Giver bred, kvantitativ indsigt fra mange respondenter, men er **ikke undersøgende**. De kan verificere udbredelsen af kendte problemer, men kan ikke afsløre ukendte frustrationer, som teamet ikke selv har formuleret spørgsmål om.

---

#### Fase 2: Interviewguiden i 5 Dele og Tidslinjekortlægning

Når brugerrejseinterviewet udføres, struktureres det som en semi-struktureret proces i fem veldefinerede faser:

```mermaid
flowchart TD
    Step1[Del 1: Introduktion<br>Tid, formål, tryghed, optagelse & samtykke] --> Step2[Del 2: Opvarmning<br>Demografi, generelle vaner & tale sig varm]
    Step2 --> Step3[Del 3: Kortlægning på Tidslinje<br>Kronologisk forløb, post-its, touchpoints & åbne spørgsmål]
    Step3 --> Step4[Del 4: Udpegning af Pains & Gains<br>Markering af lavpunkter med kryds og højdepunkter med hjerter]
    Step4 --> Step5[Del 5: Afslutning<br>Opsamling, uafklarede punkter, tak & formalia]
```

##### De 5 Trin i Interviewguiden

1. **Del 1: Introduktion**:
   * Skab en tillidsfuld stemning. Informér om projektets formål, tidsramme og hvad data skal bruges til.
   * Understreg, at der *ikke findes forkerte svar*, og at det er servicen/systemet — aldrig brugeren — der er til undersøgelse.
   * Få eksplicit samtykke til databehandling og lydoptagelse. (Det anbefales at optage med to uafhængige enheder og lade en person styre samtalen, mens en anden tager noter).
2. **Del 2: Opvarmning**:
   * Enkle, ufarlige faktuelle spørgsmål (alder, beskæftigelse, generelle vaner inden for domænet). Formålet er at lade informanten vænne sig til situationen og tale sig varm.
3. **Del 3: Selve Kortlægningen på Tidslinjen**:
   * Placér et langt papirark på bordet og sæt jer ved siden af informanten (ikke overfor, da det skaber en eksaminerende stemning).
   * Find startpunktet: Spørg åbent: *"Hvornår blev du første gang opmærksom på, at du fik brug for dette? Hvor startede idéen?"* (Rejsen starter næsten altid langt tidligere, end brugeren umiddelbart tror).
   * Notér hændelser, handlinger og touchpoints kronologisk på post-its fra venstre mod højre.
   * Stil uddybende, åbne spørgsmål til informantens indre oplevelse: *"Hvad tænkte du der?", "Hvordan oplevede du det?", "Hvad fik dig til at vælge netop den løsning?"*.
4. **Del 4: Udpegning af Pains og Gains**:
   * Gennemgå tidslinjen sammen. Bed informanten om at udpege de 1–3 mest negative punkter (*pains*), hvor frustrationen var størst, og markér dem (f.eks. med røde krydser).
   * Bed derefter informanten udpege de 1–3 mest positive oplevelser (*gains*), og markér dem (f.eks. med grønne hjerter).
5. **Del 5: Afslutning**:
   * Foretag en hurtig opsummering. Spørg: *"Er der noget vigtigt fra din oplevelse, som vi mangler at få med?"*. Sig pænt tak for tiden, udlevér eventuel respondentgave og afklar kontaktoplysninger til evt. opfølgning.

> [!info] Åbne vs. Lukkede Spørgsmål
> * **Åbne spørgsmål** (*Hvordan? Hvorfor? Hvad oplevede du?*): Inviterer informanten til at reflektere og beskrive med egne ord. Det er her, de dybe kvalitative indsigter opstår.
> * **Lukkede spørgsmål** (*Ja/Nej, specifikke tal*): Bruges udelukkende til faktatjek og verificering undervejs.

> [!todo] 🖼️ Screenshot: Post-it kortlægning på tidslinje
> **Kernebudskab:** Viser det fysiske samarbejde mellem interviewer og informant, hvor post-its placeres vandret langs en tidslinje med angivelse af handlinger og følelseskurver.
> **Placering i kilde:** *UTF-8''_Bruigerrejser_trin_for_trin_kap6.pdf*, side 46 (Illustration 6.1).

---

#### Fase 3: Analyse via Affinity Diagrams (Mønstergenkendelse)

Når flere brugerrejseinterviews er gennemført, opstår der en stor mængde ustrukturerede kvalitative data. Analysens formål er at løfte blikket fra den enkelte informants personlige fortælling til **systemiske mønstre**:

1. **Udpakning**: Alle post-its, citater og observationer fra de individuelle interviews samles på en fælles væg eller et digitalt whiteboard.
2. **Klyngedannelse (Affinity Mapping)**: Datapunkter, der omhandler beslægtede problematikker, grupperes uden forudindtagede kategorier.
3. **Navngivning af temaer**: Hver klynge forsynes med en sigende overskrift, der indkapsler den bagvedliggende udfordring (f.eks. *Uigennemskuelig prisstruktur*, *Manglende feedback i app*, *Uoverensstemmelse mellem fysisk og digital information*).
4. **Identifikation af Moments of Truth**: Analysér, hvilke klynger der direkte fører til, at brugere opgiver processen eller taber tilliden til servicen.

---

#### Fase 4 & 5: Forbedringsforslag og Grafisk Præsentation

* **Fase 4: Anbefalinger og Idégenerering**:
  * Ud fra de analyserede mønstre opstilles konkrete forbedringstiltag. Der skelnes mellem:
    * *Hurtige procesjusteringer*: Forbedret information i bekræftelsesmails, tydeligere skilte eller adfærdstræning af personale.
    * *Systemmæssige IT-ændringer*: Nye app-funktioner, integrationer mellem backend-systemer eller automatiserede notifikationer ved forsinkelser.
* **Fase 5: Professionel Præsentation**:
  * Den endelige brugerrejse opstilles i et overskueligt matrixformat, som gør det let for både ledelse, produktejere og softwareudviklere at aflæse sammenhængen mellem brugerens oplevelse og systemets touchpoints:

| Rejsefase | FØR (Forventning & Planlægning) | UNDER (Brug & Interaktion) | EFTER (Afslutning & Opfølgning) |
| :--- | :--- | :--- | :--- |
| **Brugerens mål** | Finde information, planlægge rejse/køb. | Gennemføre aktiviteten ubesværet. | Kvittering, refundering, evaluering. |
| **Handlinger** | Søger på hjemmeside, læser vilkår, bestiller. | Møder op, scanner billet/app, bruger servicen. | Rejser hjem, modtager opkrævning, evaluerer. |
| **Touchpoints** | Hjemmeside, Instagram, bookingmail. | Billetautomat, scanner, personale, fysisk rum. | E-mail, netbank, kundeservice, supportformular. |
| **Oplevelse (Følelse)** | Positiv forventning / forvirring over priser. | Stress ved defekt scanner eller tidsnød. | Lettelse eller vrede over manglende refusion. |
| **Pains (Lavpunkter)** | Utydelige betingelser, uoverskueligt UI. | Fejlmeddelelser, uvenlig betjening, lang kø. | Ingen svar fra kundeservice, urimelige gebyrer. |
| **Gains (Opture)** | Nem søgefunktion, hurtig bookingbekræftelse. | Problemfri adgang, hjælpsomt personale. | Automatisk kvittering, personlig anbefaling. |
| **IT-Krav & Løsninger** | Responsivt UI, klar prisberegner (User Story). | Robust offline-validering i app, push-beskeder. | Automatisk selvbetjeningsmodul til refusion. |

---

### Relevante Eksempler & Undervisers Cases

> [!example] Undervisers case: Camillas Teatertur (Det klassiske pensumeksempel)
> **Scenariet**:
> Camilla vil glæde sin veninde med en teaterforestilling i fødselsdagsgave. Rejsen forløber i flere faser:
> 1. *Før*: Hun ser en inspirerende reklame på Instagram (Gain). Hjemmesiden er uoverskuelig, så hun må ringe til billetkontoret. Her overtales hun til at tilkøbe en velkomstdrink i baren inden forestillingen, hvilket hun ser frem til.
> 2. *Under*: To uger senere kører de mod teatret. Det er umuligt at finde parkering i nærheden, og de cirkler rundt i lang tid. Da de ankommer i sidste øjeblik, møder de en sur billetkontrollør, der irettesætter dem for at komme for sent. De når ikke deres drink før forestillingen. I pausen vil Camilla have pengene tilbage for drinken, men bartenderen afviser bryskt med henvisning til, at drikkevarerne stod klar inden forestillingen. Forestillingen overskygges af frustration.
> 3. *Efter*: Camilla tager hjem i dårligt humør. Hun klager ikke formelt, men beslutter aldrig at sætte sine ben i teatret igen.
>
> **Læring for Teaterdirektøren (Indefra-ud vs. Udefra-ind)**:
> Teaterdirektøren sidder på sit kontor og glæder sig over gode anmeldelser, men modtager uforklarligt vrede kundehenvendelser. Uden en brugerrejse ser ledelsen kun deres kerneydelse (skuespillet på scenen). Med brugerrejsen opdager direktøren, at gæstens samlede oplevelse blev ødelagt længe inden tæppet gik — af manglende parkeringsinformation og rigide regler i baren.
>
> **Konkrete tiltag**:
> * Parkeringsvejledning integreres direkte i den digitale ordrebekræftelse.
> * Klare, kundevenlige refusionsregler i barens kassesystem ved forsinkelser.
> * Servicetræning af kontrollører i konfliktnedtrapning.

> [!example] Undervisers case: Rejsekortet som Systemudviklingscase
> I faget anvendes Rejsekortet som den gennemgående case til at koble brugerrejser til IT-arkitektur:
> * **Afgrænsning (Fase 0a)**: Mange brugere oplever smertepunktet "Glemt at tjekke ud ved skift eller ankomst", hvilket udløser unødige strafgebyrer og tab af tillid.
> * **Kortlægning (Fase 2)**: Touchpointet er den fysiske stander på perronen. Pains opstår, når brugeren er stresset, har travlt med at nå en bus, eller når standeren er placeret ulogisk.
> * **Transformation til IT-krav (User Story)**:
>   `As a pendler, I want an automatic reminder on my smartphone when leaving the train, so that I never forget to check out and avoid penalty fees.`
> * **Transformation til Use Case & Arkitektur**:
>   * *Use Case*: "Check-ud via mobil geolokation".
>   * *Systemkrav*: Backend-integration mod GPS-tjenester, push-notifikationsservice og automatisk takstberegning baseret på historiske rejsemønstre.

---

### Eksamens- & Kontrolspørgsmål

#### Spørgsmål 1: Hvorfor er en brugerrejse ikke blot en Use Case, og hvordan adskiller formålet med de to metoder sig i systemudvikling?
**Udførligt svar:**
En **brugerrejse** er en kvalitativ, helhedsorienteret kortlægning af brugerens samlede oplevelse, handlinger, tanker og følelsesmæssige udsving (*pains/gains*) over tid for at opnå et overordnet mål. Den fokuserer på det menneskelige perspektiv ("udefra-ind") og dækker mange touchpoints, hvoraf kun en del er digitale IT-systemer (rejsen omfatter også transport, fysiske omgivelser, analog skiltning og mellemmenneskelig kontakt).

En **Use Case** er derimod en formel, struktureret tekstbeskrivelse af den direkte, funktionelle interaktion mellem en ekstern aktør (bruger eller andet system) og det specifikke IT-system inden for systemgrænsen (*System Boundary*). En Use Case specificerer en succeshændelse (*Main Success Scenario / Happy Path*) samt systematiske alternative forløb og fejlhåndteringer (*Extensions*).

I systemudvikling er brugerrejsen det **problemorienterede forstadie**, der afdækker, *hvilke* problemer der overhovedet er værd at løse med software. Use Casen er den **løsningsorienterede specifikation**, der præciserer, *hvordan* softwaren trin for trin skal opføre sig for at realisere kravene.

---

#### Spørgsmål 2: Hvad er den metodiske fordel ved at kombinere interviews med observation i Fase 1 og 2, og hvilken risiko er der forbundet med "Service Safari"?
**Udførligt svar:**
Den store metodiske fordel ved at kombinere interviews med observation er, at man eliminerer fænomenet med det **idealiserede selvbillede**. Under et interview vil informanter ofte ubevidst rationalisere deres handlinger, udelade fejltrin eller beskrive, hvordan de *burde* udføre en opgave, snarere end hvordan de rent faktisk gør. Ved at observere brugeren i reelle fysiske eller digitale omgivelser får teamet et førstehåndsindtryk af faktiske tøven, tastefejl, forvirring over brugergrænseflader og alternative arbejdsgange (*workarounds*), som informanten måske har glemt eller finder for pinlige at nævne.

Risikoen ved **Service Safari** ("at tage på rejsen selv") er den såkaldte *ekspertbias*. Udvikleren eller designeren besidder en dyb forhåndsviden om systemets logik, teknologier og forretningsregler. De har derfor en tendens til at navigere uden om de barrierer, som en rigtig, uerfaren bruger ville falde i. Data fra en Service Safari risikerer dermed at afspejle udviklerens eget mentale kort frem for målgruppens reelle behov.

---

#### Spørgsmål 3: Forklar hvordan man bevæger sig fra de rå kvalitative data i Fase 2 til handlingsorienterede systemkrav i Fase 4 via et Affinity Diagram.
**Udførligt svar:**
Processen foregår i fire systematiske trin:
1. **Dekomponering (Fase 2)**: Under interviews med flere informanter noteres hændelser, observationer, citater og identificerede *pains* og *gains* på individuelle post-its langs informanternes personlige tidslinjer.
2. **Klyngedannelse via Affinity Diagram (Fase 3)**: Alle post-its samles på en fælles arbejdsflade. Teamet grupperer sedlerne ud fra underliggende ligheder og temaer uden at skele til, hvem der sagde hvad. Hver klynge navngives med en sigende overskrift, som afdækker et generelt systemisk problem (f.eks. *"Uklare regler for refusion"* eller *"Manglende bekræftelse ved tjek-ind"*).
3. **Identifikation af Moments of Truth**: Teamet vurderer, hvilke klynger der er direkte skyld i, at brugerne taber tillid eller forlader processen.
4. **Kravgenerering (Fase 4)**: De overordnede problemer transformeres til systemkrav:
   * Det overordnede formål formuleres som en **User Story** (`As a... I want... so that...`), som prioriteres i et Product Backlog efter MoSCoW- eller MVP-princippet.
   * Interaktionen detaljeres i en **Use Case** med specifikation af *Main Success Scenario* og *Extensions*.
   * Der opstilles målbare **ikke-funktionelle krav** (NFR), f.eks. maksimal svartid på tjek-ud eller oppetid på mobilnotifikationer, som direkte modvirker de fundne *pains*.

---

#### Spørgsmål 4: Hvad kendetegner en god eksamenspræsentation af en brugerrejse (Fase 5), og hvilke faldgruber skal undgås?
**Udførligt svar:**
En optimal eksamenspræsentation af en brugerrejse i faget Systemudvikling skal demonstrere **metodisk stringens og rød tråd**:
* **Hvad der skal inkluderes**:
  * En tydelig kobling til en veldefineret **Persona**, så eksaminator forstår, hvem rejsen repræsenterer.
  * En klar redegørelse for den **empiriske metode** (hvem blev interviewet/observeret, hvordan blev data indsamlet?).
  * En visuelt overskuelig matrixopstilling opdelt i **Før, Under og Efter**, hvor handlinger, touchpoints, pains og gains er entydigt adskilt.
  * Tydelig fremhævelse af **Moments of Truth** og den følelsesmæssige kurve.
  * Direkte sporbarhed frem til de **anbefalede IT-krav og forretningsmæssige forbedringer**.
* **Typiske faldgruber at undgå**:
  * *At forveksle brugerrejsen med et procesdiagram/flowchart*: En brugerrejse handler om menneskelige oplevelser, følelser og forventninger — ikke kun om systemets interne datastrukturer.
  * *Manglende empiri*: At præsentere en brugerrejse, der udelukkende bygger på gruppens egne frie gæt uden kontakt til rigtige brugere.
  * *Manglende Før- og Efter-faser*: Kun at fokusere på det øjeblik, hvor brugeren står foran skærmen, og glemme forberedelsen og opfølgningen.
  * *Ingen kobling til systemudvikling*: At stoppe ved de grafiske post-its uden at vise, hvordan indsigterne bliver til User Stories, Use Cases og domæneklasser.
