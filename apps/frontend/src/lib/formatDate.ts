/** One date style everywhere a customer reads a date: "12 Dec 2026". */
const DATE: Intl.DateTimeFormatOptions = { day: 'numeric', month: 'short', year: 'numeric' };
const DATE_TIME: Intl.DateTimeFormatOptions = { ...DATE, hour: 'numeric', minute: '2-digit' };

export function formatDate(value: string | number | Date): string {
  return new Date(value).toLocaleDateString('en-IN', DATE);
}

/** "12 Dec 2026, 3:05 pm" */
export function formatDateTime(value: string | number | Date): string {
  return new Date(value).toLocaleString('en-IN', DATE_TIME);
}
