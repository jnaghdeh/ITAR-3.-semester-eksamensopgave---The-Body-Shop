// TEMPORARY PHASE 1 BUILD STUB (T005): keeps `tsc --noEmit && vite build` green during Setup.
// Will be replaced by the real responsive AppShell, auth guards, and routes in Phase 2 (T021).
export default function App() {
  return (
    <main className="flex min-h-screen items-center justify-center bg-stone-50 p-6">
      <div className="max-w-md rounded-2xl border border-stone-200 bg-white p-8 text-center shadow-sm">
        <h1 className="text-2xl font-semibold text-brand-900">BodyShift</h1>
        <p className="mt-2 text-sm text-stone-600">
          Vagtplan, vagtbytte, vagtchat og tidsregistrering for The Body Shop.
        </p>
      </div>
    </main>
  );
}
