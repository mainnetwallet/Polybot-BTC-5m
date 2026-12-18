import { useEffect, useMemo, useState } from "react";
import type { AutoTradeSettings } from "../../api/types";
import { cx } from "../../lib/format";
import { DEFAULTS, GROUPS, diffDraft, toDraft, validateDraft, type Draft, type FieldDef } from "../../lib/autotrade";
import { Card } from "../Card";

interface Props {
  settings: AutoTradeSettings | null;
  onSave: (changes: Partial<AutoTradeSettings>) => Promise<{ ok: boolean; error?: string }>;
  onReset: () => Promise<{ ok: boolean; error?: string }>;
}

function Field({ def, value, error, onChange }: { def: FieldDef; value: string | boolean; error?: string; onChange: (v: string | boolean) => void }) {
  if (def.kind === "bool") {
    return (
      <label className="flex cursor-pointer items-center justify-between gap-3 py-1.5 text-[13px] text-slate-300">
        <span>{def.label}</span>
        <input type="checkbox" checked={Boolean(value)} onChange={(e) => onChange(e.target.checked)} className="h-4 w-4 accent-[#5ab0ff]" />
      </label>
    );
  }
  return (
    <label className="block min-w-0">
      <span className="label">{def.label}</span>
      <input
        type="number"
        inputMode="decimal"
        className="input input-sm mono mt-1"
        value={String(value)}
        step={def.step ?? (def.kind === "int" ? 1 : "any")}
        min={def.min}
        max={def.max}
        aria-invalid={error ? "true" : undefined}
        onChange={(e) => onChange(e.target.value)}
      />
      {error ? <span className="mt-1 block text-[11.5px] text-down">{error}</span> : def.hint ? <span className="mt-1 block text-[11.5px] text-slate-600">{def.hint}</span> : null}
    </label>
  );
}

/** Grouped settings with inline validation (same rules as the server). Save sends only the changed fields. */
export function SettingsForm({ settings, onSave, onReset }: Props) {
  const [draft, setDraft] = useState<Draft | null>(null);
  const [busy, setBusy] = useState(false);

  // adopt the saved values when they arrive or change on the server, unless the person is mid-edit
  const savedKey = settings ? JSON.stringify(settings) : "";
  useEffect(() => {
    if (settings) setDraft(toDraft(settings));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [savedKey]);

  const errors = useMemo(() => (draft ? validateDraft(draft) : {}), [draft]);
  const changes = useMemo(() => (draft && settings ? diffDraft(draft, settings) : {}), [draft, settings]);
  const dirty = Object.keys(changes).length > 0;
  const invalid = Object.keys(errors).length > 0;

  if (!settings || !draft) {
    return (
      <Card title="Settings">
        <p className="py-6 text-[12.5px] text-slate-600">Loading…</p>
      </Card>
    );
  }

  const set = (key: string, value: string | boolean) => setDraft((d) => ({ ...(d as Draft), [key]: value }));

  const save = async () => {
    if (invalid || !dirty) return;
    setBusy(true);
    await onSave(changes);
    setBusy(false);
  };

  const reset = async () => {
    if (!window.confirm("Reset all Auto Trade settings to their defaults?")) return;
    setBusy(true);
    const result = await onReset();
    setBusy(false);
    if (!result.ok) setDraft(toDraft(DEFAULTS));
  };

  return (
    <Card
      title="Settings"
      right={dirty ? <span className="text-amber">Unsaved changes</span> : "Saved"}
    >
      <div className="space-y-4">
        {GROUPS.map((group) => {
          // the group's on/off flag is a switch in its header instead of an "Enabled" row inside
          const flag = group.fields.find((def) => def.kind === "bool");
          return (
            <fieldset key={group.id} className="tile min-w-0 p-4">
              <div className="mb-1 flex items-center justify-between gap-3">
                <legend className="float-left text-[14px] font-semibold text-slate-100">{group.title}</legend>
                {flag ? (
                  <button
                    type="button"
                    role="switch"
                    aria-checked={Boolean(draft[flag.key])}
                    aria-label={`${group.title} enabled`}
                    className="switch"
                    onClick={() => set(flag.key, !draft[flag.key])}
                  />
                ) : null}
              </div>
              <div className="clear-both" />
              {group.note ? <p className="mb-3 text-[12px] text-slate-500">{group.note}</p> : null}
              <div className={cx("grid gap-x-4 gap-y-3", "sm:grid-cols-2 xl:grid-cols-3")}>
                {group.fields
                  .filter((def) => def !== flag)
                  .map((def) => (
                    <Field key={def.key} def={def} value={draft[def.key]} error={errors[def.key]} onChange={(v) => set(def.key, v)} />
                  ))}
              </div>
            </fieldset>
          );
        })}
        <div className="flex flex-wrap items-center justify-end gap-3 border-t border-white/5 pt-4">
          <button type="button" className="btn btn-ghost" onClick={() => void reset()} disabled={busy}>
            Reset to defaults
          </button>
          <button type="button" className="btn btn-primary" onClick={() => void save()} disabled={busy || !dirty || invalid}>
            {busy ? "Saving…" : "Save"}
          </button>
        </div>
      </div>
    </Card>
  );
}
