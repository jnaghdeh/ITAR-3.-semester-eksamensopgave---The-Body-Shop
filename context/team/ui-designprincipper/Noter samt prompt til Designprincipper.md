Her er en færdig prompt til Batch 26 — og en forklaring på, hvorfor de 19 principper giver jer et kæmpe forspring til eksamen.

---

### 1. Klar prompt til når I når Batch 26
*(Forudsætter, at I først har lagt listen i `context/team/ui-designprincipper.md`)*

```text
/speckit-implement T136-T140 - Når du udfører T138 (UI/UX-, mobil- og WCAG-audit på frontend/src/), skal du også læse `context/team/ui-designprincipper.md` og bruge alle 19 designprincipper aktivt til at polere brugerfladen på tværs af appen.

Sørg bl.a. for:
- Global opsætning i `frontend/src/index.css` og `tailwind.config.ts` (OKLCH-farvetokens med >= 4,5:1 kontrast, `font-variant-numeric: tabular-nums` på alle tidspunkter/timer/kronebeløb/statistik, `safe-area`-padding til iPhone notch/home bar, kerning & læsbar linjehøjde/leading samt snappe `< 300ms` interruptible overgange).
- Tydelig touch-target og bigger-hit-area (`>= 44x44 px` på mobil inkl. ikonknapper), `Enter` to submit på formularer/chat (`Shift+Enter` for linjeskift), origin-aware modaler/popovers, tydelig affordance, staging of focus, Gestalt-gruppering, højfrekvente handlinger (chat, stempel ind/ud, tjekliste) holdes helt lette uden tunge animationer, og vigtige milepæle (*Udgiv vagtplan*, *Godkend bytte*, *Stempel ud*) får klar feedback.

Kør alle relevante frontend- og backend-tests (inkl. `npm test`, build, `pytest` og `ruff`) samt quickstart E2E-tjek til sidst, og giv mig en kort oversigt over ændrede filer, testresultat, hvordan designprincipperne blev omsat, og hvad jeg bør tjekke manuelt i browseren (både 375px mobil og desktop), før jeg committer.
```

*(Hvis du vil holde Batch 26 lidt mere overskuelig, kan du også køre `T138`+designpolering i én prompt før `T139-T140`, så du kan godkende den visuelle designpolering særskilt — det bestemmer du selv).*

---

### 2. Hvad jeg mener med, at det er et stærkt punkt til eksamen
Til en 3. semester-eksamen ender mange grupper med en meget "standard AI-genereret" brugerflade, hvor de kun kan sige *"vi bad den lave det pænt i Tailwind"*. Med jeres 19 principper kan I i stedet argumentere **fagligt, konkret og sporbart**:

1. **Fra abstrakt "god UX" til konkrete designprincipper (Systemudvikling & FURPS+):**  
   I kan pege direkte i koden og sige: *"Vi har ikke bare gættet os til brugervenlighed – vi har bevidst brugt **Jakob's Law** (chat og mobilnavigation ligner WhatsApp/kendte apps, så medarbejderne ikke skal oplæres), **Gestalt-principperne** (vagtplanens dage og bemandingshuller er visuelt grupperet så øjet fanger problemer straks), **Tabular numbers** (vagttider og lønbudget står snorlige i kolonner uden at hoppe) og **Frequency of use** (daglig indstempling og vagtchat er lynhurtige uden forstyrrende animation, mens sjældne handlinger som 'Udgiv vagtplan' giver tydelig feedback)."*

2. **Direkte kobling til jeres Persona-analyse:**  
   - **Medarbejder på farten (mobil `375px`):** *Touch targets ≥ 44px*, *Bigger hit areas*, *Safe area* (notch/home bar) og *Enter to submit* løser præcis, at en ungarbejder kan stemple ind eller melde syg med én hånd på mobilen.
   - **Anna som Butikschef (desktop):** *OKLCH-farver* med ensartet lysstyrke + *Staging the focus* + *Origin-aware* advarselsmodaler gør komplekse ugeplaner og 7 lovregler overskuelige uden at overvælde hende.

3. **Bevis på ejerskab over AI'en (`T2 › 10` – AI, prompts og ejerskab):**  
   Censor og underviser kigger skarpt efter, om *I* styrer AI'en eller omvendt. At kunne vise, at I selv har formuleret konkrete UI/UX-designprincipper (`ui-designprincipper.md`) og bevidst brugt dem til at løfte et fungerende system i slutfasen, demonstrerer præcis den kritiske AI-styring og faglighed, I bliver vurderet på.