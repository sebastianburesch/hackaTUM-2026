export const format = new Intl.NumberFormat("en").format;
export const dateFormat = new Intl.DateTimeFormat("en", { dateStyle: "medium", timeZone: "UTC" });
export const percent = new Intl.NumberFormat("en", { style: "percent", maximumFractionDigits: 1 }).format;
