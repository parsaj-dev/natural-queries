// The date of the province's download the Parquet was built from. The deploy
// reads it from the data release's manifest.json and passes it in as
// VITE_DATA_DATE (YYYY-MM-DD). Builds without it (local dev) show no date.

export function formatDataDate(value: string | undefined): string | null {
  if (!value || !/^\d{4}-\d{2}-\d{2}$/.test(value)) {
    return null;
  }
  const date = new Date(`${value}T12:00:00Z`);
  if (Number.isNaN(date.getTime())) {
    return null;
  }
  return date.toLocaleDateString('en-CA', {
    day: 'numeric',
    month: 'long',
    year: 'numeric',
    timeZone: 'UTC',
  });
}

export const DATA_DATE = formatDataDate(import.meta.env.VITE_DATA_DATE);
