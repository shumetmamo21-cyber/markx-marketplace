import { FIELD } from "@/lib/ui";
import { UNITS } from "@/lib/unit-list";
import { type Unit, unitWord, type UnitWords } from "@/lib/units";

/** What the shop sells it by (D-215). The price is for one of it. */
export function SoldBy({ unit, label, hint, units }: { unit: string | undefined; label: string; hint?: string; units: UnitWords }) {
  return (
    <label className="block space-y-1">
      <span className="text-sm font-semibold">{label}</span>
      <select name="unit" defaultValue={UNITS.includes(unit as Unit) ? unit : "piece"} className={FIELD}>
        {UNITS.map((one) => <option key={one} value={one}>{one === "piece" ? units.piece_one : unitWord(1, one, units)}</option>)}
      </select>
      {hint ? <span className="block text-sm text-slate">{hint}</span> : null}
    </label>
  );
}
