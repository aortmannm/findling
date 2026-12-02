/** Form fields from a connector's settings schema (Pydantic's JSON schema). */

export type FieldKind = "text" | "password" | "number" | "boolean" | "list";

export interface Field {
  name: string;
  /** Rarely changed; the form tucks these away. */
  advanced: boolean;
  label: string;
  kind: FieldKind;
  required: boolean;
  description: string;
  default: unknown;
}

interface Property {
  type?: string;
  format?: string;
  title?: string;
  description?: string;
  default?: unknown;
  anyOf?: Property[];
  items?: Property;
  /** Set by a connector (`json_schema_extra={"x-advanced": True}`) for rarely changed settings. */
  "x-advanced"?: boolean;
}

export interface Schema {
  properties?: Record<string, Property>;
  required?: string[];
}

function kindOf(property: Property): FieldKind {
  const concrete = property.anyOf?.find((p) => p.type !== "null") ?? property;
  if (concrete.format === "password") return "password";
  if (concrete.type === "boolean") return "boolean";
  if (concrete.type === "integer" || concrete.type === "number") return "number";
  if (concrete.type === "array") return "list";
  return "text";
}

const ADVANCED = new Set(["poll_interval", "verify_tls", "timeout", "max_rate", "webhook_secret"]);

/** Required fields first, then the rest in schema order. */
export function fields(schema: Schema): Field[] {
  const required = new Set(schema.required ?? []);
  const list = Object.entries(schema.properties ?? {}).map(([name, property]) => ({
    name,
    advanced: ADVANCED.has(name) || property["x-advanced"] === true,
    label: property.title ?? name,
    kind: kindOf(property),
    required: required.has(name),
    description: property.description ?? "",
    default: property.default,
  }));
  return [...list.filter((f) => f.required), ...list.filter((f) => !f.required)];
}

/** Form values (all strings or booleans) to settings; empty optional fields are left out. */
export function settingsFrom(
  list: Field[],
  values: Record<string, string | boolean>,
): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  for (const field of list) {
    const value = values[field.name];
    if (field.kind === "boolean") {
      if (typeof value === "boolean" && value !== field.default) out[field.name] = value;
      continue;
    }
    const text = typeof value === "string" ? value.trim() : "";
    if (!text) continue;
    if (field.kind === "number") out[field.name] = Number(text);
    else if (field.kind === "list")
      out[field.name] = text
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean);
    else out[field.name] = text;
  }
  return out;
}

/** Saved settings to form values: the inverse of `settingsFrom`; missing fields are empty. */
export function valuesFrom(
  list: Field[],
  settings: Record<string, unknown>,
): Record<string, string | boolean> {
  const out: Record<string, string | boolean> = {};
  for (const field of list) {
    const value = settings[field.name];
    if (field.kind === "boolean")
      out[field.name] = typeof value === "boolean" ? value : field.default === true;
    else if (Array.isArray(value)) out[field.name] = value.join(", ");
    else out[field.name] = value == null ? "" : String(value);
  }
  return out;
}
