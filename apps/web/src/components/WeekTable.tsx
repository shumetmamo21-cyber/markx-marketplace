import { formatHour, weekdayNames } from "@/lib/format";
import type { components } from "@/lib/api/schema";
import { fill, type Locale, type Messages } from "@/lib/i18n";

/** A shop's hours, one line for each day of the week (D-171). */
export function WeekTable({ week, lang, t }: { week: (components["schemas"]["DayHours"] | null)[]; lang: Locale; t: Messages["hours"] }) {
  const names = weekdayNames(lang);
  return (
    <dl>
      {week.map((day, at) => (
        <div key={names[at]} className="flex flex-wrap gap-x-4 py-1">
          <dt className="w-24 text-slate">{names[at]}</dt>
          <dd className="min-w-0 break-words font-semibold">
            {!day ? t.closedDay : day.break_from && day.break_to
              ? fill(t.weekBreak, { from: formatHour(day.open, lang), breakFrom: formatHour(day.break_from, lang), breakTo: formatHour(day.break_to, lang), to: formatHour(day.close, lang) })
              : fill(t.week, { from: formatHour(day.open, lang), to: formatHour(day.close, lang) })}
          </dd>
        </div>
      ))}
    </dl>
  );
}
