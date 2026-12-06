Brugertest

**3\. Opvarmning (ca. 2 min)**  
**Bed testpersonen åbne startsiden og logge ind:**

**Medarbejder-test: Log ind som freja@bodyshift.dk / BodyShiftDev2026\!.**  
**Chef-test: Log ind som anna@bodyshift.dk / BodyShiftDev2026\!.**  
**Spørgsmål under opvarmning: "Prøv at kigge på skærmen, før du klikker på noget. Hvad er dit førstehåndsindtryk? Hvad tænker du, du kan bruge dette system til?"**

**Resultat:** Login fungerede fint for brugeren

**Opgave A1: Få overblik over vagter og kolleger**  
Opgave til testpersonen: "Forestil dig, at du sidder i bussen på vej til studie og vil tjekke, hvornår du skal arbejde næste gang \- og hvem af dine kolleger du skal på vagt sammen med. Find de oplysninger, og se også om du kan få dine vagter ind i din egen telefonkalender (f.eks. Apple eller Google Kalender)."  
Observatør-fokus: Finder testpersonen nemt sine vagter, mødetid, pause og kolleger på samme vagt? Er .ics-kalenderfunktionen forståelig uden teknisk forklaring? Er der vandret scroll eller for små knapper på mobil

**RESULTAT:**

-  Det fandt testpersonen nemt 

“*Det står vel allerede på forsiden når man kommer ind i appen, kan se at jeg har en vagt den 5 december med nadia*”

**Opgave A2: Indmelde fravær / eksamen inden deadline**  
Opgave til testpersonen: "Du har lige fundet ud af, at du har en eksamen i næste måned \[vælg en åben dato i næste måneds åbne planlægningsperiode\]. Indmeld til chefen, at du ikke kan arbejde den dag."  
Observatør-fokus: Forstår brugeren forskellen på Utilgængelighed og Ferieønske? Er deadline tydelig? Giver status og knapper mening efter indsendelse?

**RESULTAT:**

- Testpersonen virker forvirret og har svært ved at finde ud af, hvor hun kan anmode om fri. Hun vælger derfor at gå ind i chatten og skrive til sin chef, hvorefter hun melder sig syg i stedet.

*“Altså, det ved jeg ikke helt. Jeg tænker, at jeg går ind og skriver til min chef, eller også melder jeg mig syg, for jeg tror ikke, at nogen kan tage vagten for mig, nu hvor jeg ikke kan finde ud af, hvor jeg skal anmode om fri.”*

**Teamets noter:** “Ændre i nogle af navnene. I stedet for “Utilgængelighed”, så kan vi kalde den for “Fraværsanmodning”. I stedet for “Teamoversigt” burde den måske hedde “Vagtoversigt”. “Vagt- og teamchat” skal bare hedde “chat”. 

**Opgave A3: Bytte en vagt eller byde på en ledig vagt**  
Opgave til testpersonen: "Du vil gerne af med en af dine kommende vagter og spørge en kollega, om I kan bytte \- eller tjekke, om der ligger nogle ledige vagter, du kan tage i stedet. Prøv at se dine muligheder og stil spørgsmål ved vagten, hvis du vil koordinere med kollegerne."  
Observatør-fokus: Forstår brugeren, hvornår en kollega kan/ikke kan bytte? Er det tydeligt, hvorfor en kollega evt. er blokeret? Finder brugeren vagtchatten på den konkrete vagt, og er det tydeligt, at private telefonnumre ikke deles?

\- Testpersonen finder hurtigt ud af, hvor hun kan bytte sin vagt, og vælger en kollega, som hun ønsker at bytte med. Hun får dog en advarsel, da hun glemmer at vælge, hvilken vagt hun ønsker at bytte. 

*“Jeg tænker, at det vil give mening, hvis den funktion lå under vagtbytte. Det ser ikke ud til at være så svært at forstå.”*

**Teamets noter:** “Når man går under “Ledige vagter & bytte”, så skal man starte på siden “Nyt bytte” og ikke “Ledige”.

**Opgave A4: Læse officielle beskeder & skrive i chatten**  
Opgave til testpersonen: "Chefen har lagt en vigtig besked ud til butikken, og der er også kommet chatbeskeder. Find chefens officielle opslag, bekræft at du har læst det, og skriv derefter en direkte besked til Anna Jacobsen i chatten."  
Observatør-fokus: Kan brugeren skelne mellem Opslagstavle og Vagt- og teamchat? Opdages de røde notifikations-badges? Bliver læsekvittering (Markér som læst / Leveret/Læst) bemærket?

\- Testpersonen går først ind i chatten, da hun forventer at finde chefens besked der. Hun opdager dog hurtigt, at beskeden findes under opslag. Hun undrer sig over, at opslaget allerede er markeret som læst, uden at hun selv har bekræftet det.

*“Det er vel nok under chat, eller vent, det er under opslag. Vi får snart nye varer, kan jeg se, uha. Jeg kan ikke selv bekræfte, at jeg har læst opslaget. Det står der allerede, at jeg har.”*

**Teamets noter:** “Opslaget vil rigtigt have stået som ulæst, og man skal selv trykke “Marker som læst”. Da vi lavede testen glemte vi at restart Docker.

**Opgave A5: Stemple ind/ud og tjekke personlige timer**  
Opgave til testpersonen: "Du møder ind på arbejde nu (eller vil se dine registrerede timer for denne måned). Tjek hvordan du registrerer din arbejdstid, og se om der er en tidligere registrering, der mangler at blive godkendt."  
Observatør-fokus: Forstår brugeren, om de har en vagt i dag eller ej? Er statusser (Godkendt, Afventer godkendelse, Returneret) forståelige på mobil?

\- Testpersonen har svært ved at finde ud af, hvor hun kan stemple ind, da hun ikke lægger mærke til menuen i venstre øverste hjørne. Jeg må derfor gøre hende opmærksom på menuen, hvorefter hun finder funktionen. Hun giver dog udtryk for, at funktionen med fordel kunne placeres et mere centralt sted i systemet.

*“Jeg kan ikke helt se, hvor det skulle være. Nå okay, inde i menuen under Stempel og tider, fedt. Dog kunne jeg godt tænke mig, at det lå et mere centralt sted, måske under vagter, når man trykker på selve vagten.”*

**Teamets noter**: “Evt. i stedet for “Timer” nede i baren, så skal vi kalde den noget andet. Man kunne også have den på startsiden, så man hurtigt kan trykke på den.

**Opgave A6: Akut sygdom & fritidsro (indstillinger)**  
Opgave til testpersonen: "1) Forestil dig, at du vågner med feber og må melde dig syg til en kommende vagt \- vis hvor du ville gøre det (du behøver ikke bekræfte helt til sidst, eller bekræft på en testvagt). 2\) Du vil gerne undgå at blive forstyrret af gruppechat på dine fridage og vil skifte til mørkt tema. Tilpas dine indstillinger."  
Observatør-fokus: Opfatter brugeren sikkerhedspop-up'en ved sygemelding? Forstår brugeren, at kritiske vagtopdateringer ikke kan slås fra? Virker mørkt tema læsbart overalt?

\- Testpersonen finder hurtigt ud af, hvor hun skal melde sig syg, da hun tidligere har benyttet funktionen. Hun oplever, at processen er nem og hurtig.

*“Ja, det ved jeg godt, hvordan man gør, for det gjorde jeg før, da jeg skulle tage fri. Det er meget nemt og hurtigt.”*

\- Testpersonen går som det første ind i menuen, da hun tidligere har bemærket, at der findes indstillinger. Hun forventer, at hun her kan ændre sine notifikationsindstillinger og systemets tema.

*“Jeg tænker, at jeg vil tjekke menuen ud, for jeg så, at der var nogle indstillinger. Jeg tænker, at det måske er der, hvor man kan slå meddelelser fra og ændre temaet.”*

**Teamets noter:** “Fedt\!”

**5\. Del B \- Testopgaver for Butikschef (Desktop/Tablet, ca. 15–20 min)**  
**(Logget ind som Anna Jacobsen \- anna@bodyshift.dk)**  
**Opgave B1: Godkende fravær og sygemelding**  
Opgave til testpersonen: "Du sidder hjemme og åbner systemet for at tjekke, om der er medarbejdere, der har meldt ferie, utilgængelighed eller sygdom, som kræver din godkendelse. Find det og tag stilling til det \- og tjek bagefter hele teamets fravær samlet for måneden."  
Observatør-fokus: Finder chefen ud af, at godkendelser sker under Utilgængelighed (med rød badge), mens Fraværskalender kun er et samlet overblik? Giver den røde vs. grønne pop-up ved sygemelding mening?

\- Testpersonen starter med at kigge i menuen og går først ind under opslag. Hun ændrer dog hurtigt mening og navigerer i stedet ind under utilgængelighed, hvor hun finder og godkender sygemeldingen. Hun bliver positivt overrasket over, at godkendelsen udløser en notifikation på telefonen.

*“Jeg tænker, at det giver mening, at det ligger under utilgængelighed. Jeps, det gjorde det. Så tænker jeg lige, at jeg accepterer Jasminas sygemelding. Det bliver hun sikkert glad for. What, jeg får en besked på min telefon om, at min sygemelding er godkendt.”*

**Teamets Noter:** “Fedt, det giver mening.

**Opgave B2: Planlægge vagter, regeladvarsel & auto-planlægning**  
Opgave til testpersonen: "Åbn næste måneds vagtplankladde. Prøv først at oprette en vagt manuelt til en medarbejder (f.eks. en nyansat alene eller en åbnevagt), og prøv derefter at lade systemet hjælpe dig med at fylde kladden ud."  
Observatør-fokus: Forstår chefen fejl-/advarselsteksterne (konkret regelårsag \+ nød-override vs. ikke-tilsidesættelig dobbeltbooking)? Giver knappen til auto-udfyldning og dens opsummering mening?

Test personen kigger lidt rundt i menuen og går dermed ind vagtplanlægger og tilføjer en vagt 

“*Det gir nok mening at den lægger under vagtplanlægger, nemt så oprette jeg lige en vagt. Ups jasmina er allerede på arbejde den dag så jeg får en advarsel, nåh så må jeg vælge en anden medarbejder.* “

**Teamets noter:** “Dsv. prøvede hun ikke auto-udfyld kladden…”

**Opgave B3: Godkende et vagtbytte & sende et driftsopslag**  
Opgave til testpersonen: "1) Tjek om der ligger vagtbytter, der venter på din godkendelse. 2\) Send en officiel besked ud kun til de medarbejdere, der har ansvar for at åbne/lukke butikken, og tjek hvem der har læst dine tidligere opslag."  
Observatør-fokus: Finder chefen hurtigt godkendelseskøen og læsekvitteringslisten (Læst / Mangler at læse)?

\- Testpersonen går straks ind under Ledige vagter og vagtbytte, hvor hun godkender vagtbyttet mellem Freja og Jasmina. Hun har nemt ved at forstå funktionen og vurderer, at begge medarbejdere opfylder kravene til de pågældende vagter.

*“Ja okay, det er vel bare at gå ind under vagtbytte, og så tænker jeg bare at godkende, da de opfylder kravene til de forskellige vagter.”*

\- Testpersonen har nemt ved at oprette en besked til medarbejderne. Hun vælger at markere beskeden som vigtigt og sende det til alle medarbejdere for at sikre, at de bliver opmærksomme på beskeden.

*“Jeg tænker den grønne, ja, og så skrive. Ved ikke, måske vigtigt, så medarbejderne faktisk gider at læse det. Og så vælge alle og spørge, om en af dem vil på vagt med mig mandag, så vi også kan få sat nogle varer op.”*

**Teamets noter:** “Lille fejl ang. testen. Der blev aldrig valgt, at det kun er til åbne/lukke ansvarlige. Dog så er det meget intiutivt at gøre, når man skal oprette et driftopslag.”

**Opgave B4: Godkende timer og eksportere til salary.dk**  
Opgave til testpersonen: "Det er sidst på måneden, og du skal gøre lønnen klar. Tjek medarbejdernes indberettede timer, godkend eventuelle afvigelser, og få dannet den fil, der skal sendes til lønsystemet (salary.dk)."  
Observatør-fokus: Giver rækkefølgen af sektionerne (godkendelser/eksport øverst, normtimer & budget nederst) mening? Forstår chefen blokeringen, hvis ikke alle registreringer er godkendt før eksport?

\- Testpersonen finder hurtigt frem til lønkontrol, men virker forvirret, da hun kommer ind på siden. Hun er usikker på, om timerne skal godkendes for hele måneden eller for hver enkelt vagt. Hun foreslår derfor en månedsoversigt, hvor man kan vælge den enkelte medarbejder, se alle vedkommendes vagter og rette eventuelle fejl.

*“Okay, jeg skal vel bare godkende, hvis timerne passer, men jeg forstår ikke helt, om det er for hele måneden, eller om det bare er hver enkelt vagt, man godkender. Det ville nok være smartere, hvis man godkender for hele måneden og kan trykke på en person, se alle vagterne for måneden og rette i dem, hvis der er noget, der ikke passer.”*

**Teamets noter:** “Lidt dårligt eksempel der bliver vist på prototypen. Det skal vi få ændret i.”

**Opgave B5: Oprette eller deaktivere en medarbejder**  
Opgave til testpersonen: "En ny medarbejder starter i butikken på deltid næste uge. Vis hvor du opretter profilen og giver vedkommende adgang \- og hvor du fjerner adgangen igen, hvis en medarbejder stopper."  
Observatør-fokus: Er engangsadgangskode-flowet og kompetencevalget forståeligt? Finder chefen deaktivering/genaktivering/sletning intuitivt?

\- Testpersonen orienterer sig kort i menuen og går derefter ind under Medarbejdere, hvor hun hurtigt opretter en ny medarbejder. Hun oplever, at funktionens placering er logisk, og at oprettelsesprocessen er nem og overskuelig.

*“Jeg tænker, at det vil give bedst mening, hvis man kan oprette en medarbejder under Medarbejdere, så det er helt fint. Ja, det virker nemt og overskueligt.”*

**Teamets noter:** “Fedt\! Dejligt\!”

**7\. Efterinterview / Debriefing (ca. 5 min)**  
**Stil disse åbne spørgsmål, når alle opgaver er gennemført:**

**"Hvad fungerede bedst for dig i systemet \- og hvorfor?"**  
Selve vagtbyttesystemet, muligheden for hurtigt og nemt at skrive direkte til chefen og de andre medarbejdere internt, samt hvor nemt det er at melde sig syg og bytte vagter 

**"Hvor blev du mest i tvivl, eller hvor gjorde systemet noget andet, end du forventede?"**  
“Hele lønsiden var lidt forvirrende, i forhold til at man godkendte vagterne enkeltvis frem for ugevis eller for en hel måned ad gangen.” 

**"Var der ord, statusser eller advarsler, der virkede uklare eller svære at forstå?"**

Der var ikke nogen ord eller advarsler, der var svære at forstå, synes jeg, som medarbejder. Måske mere fra chefens side, hvor jeg hurtigt blev lidt forvirret, da jeg var inde på lønsiden. Jeg vidste godt, hvordan man eksporterede CSV-filen, men der var meget andet at forholde sig til. Det har ikke så meget med selve ordvalget at gøre, men måske kunne man gøre siden lidt mere enkel og overskuelig. 

**"Sammenlignet med en papirkalender i baglokalet og en WhatsApp-gruppe: Hvilke ting sparer tid her, og mangler der noget i din hverdag?"**  
“Det er langt bedre med et velfungerende digitalt system. Jeg synes allerede, at det var meget nemmere at håndtere end vores nuværende arbejdsgang, og det er en fordel, at man hele tiden kan have systemet med sig.*”* 

**"Hvis du kun måtte ændre én ting ved systemet i morgen, hvad skulle det så være?"**

**“Der er klart nogle ting, jeg ville ændre.**

1.  Jeg ville undlade at have så meget tekst under vagterne. På forsiden synes jeg eksempelvis, at det er fedt, at jeg hurtigt kan se min vagt og tidspunktet. De øvrige informationer, såsom hvem jeg skal arbejde sammen med, og hvilke arbejdsopgaver jeg har, behøver ikke at stå der med det samme. Det bliver hurtigt overvældende med så meget information om en enkelt vagt. En god idé kunne være at have en lille knap, hvor der står ‘Læs mere’, som viser de øvrige informationer, når man trykker på den. Når jeg eksempelvis skal aftale noget med mine veninder, vil jeg gerne hurtigt kunne se, hvornår jeg har vagter, uden at skulle scrolle så meget. Det kunne derfor enten være en separat side eller en dropdown-menu.

**Teamets noter:** “Lad os få inkluderet mere i Teamoversigt (der skal ændres navn til “Vagtoversigt”, og fylde den mere ud, så “Min vagtplan”, altså startsiden ser mindre rodet ud og mere lige til.

2.  Jeg synes også, at der måske er for mange forskellige dele af appen. Menuen er fed, men man bliver hurtigt overvældet af de mange funktioner, man skal forholde sig til. Eksempelvis kunne de fire sider herunder måske samles til to eller tre sider, da vagtplanen og vagtchatten indeholder lidt af det samme, bortset fra at den ene har en chatfunktion. Det samme gælder vagtbytte, som måske kunne placeres under enten chatten eller vagtplanen. Jeg synes generelt, at der er meget at forholde sig til, så jeg ville på en eller anden måde forsøge at skære ned på antallet af sider  
     
3.  Jeg synes, at hele lønsiden skulle forenkles, som jeg nævnte tidligere. Man kunne måske have en oversigt for en hel måned, hvor man kan trykke på den enkelte medarbejder og se vedkommendes vagter for hele måneden. Det skulle selvfølgelig være en opdateret oversigt, der tager højde for vagtbytte og sygemeldinger, så man derfra kan redigere og godkende timerne. Jeg synes, at det er alt for rodet, som det er nu.  
     
4. Der er flere steder i appen, hvor der står meget unødvendig tekst, som man sagtens kunne undvære. Jeg tror, at det ville skabe mere værdi for appen, hvis man fjernede den overflødige tekst og gjorde systemet mere enkelt og overskueligt.”