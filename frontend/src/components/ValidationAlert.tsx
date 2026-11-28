"use client";

export type ValidationErrors = Record<string, string>;

export function validationClass(errors: ValidationErrors, field: string): string {
  return errors[field] ? "border-red-500 ring-2 ring-red-200 validation-invalid" : "";
}

export function focusFirstInvalid(field?: string): void {
  if (!field || typeof document === "undefined") return;
  const element = document.getElementById(field);
  if (!element) return;
  element.scrollIntoView({ behavior: "smooth", block: "center" });
  if (element instanceof HTMLElement) {
    window.setTimeout(() => element.focus({ preventScroll: true }), 150);
  }
}

export function InlineFieldError({ message }: { message?: string }) {
  return message ? <small className="field-error">{message}</small> : null;
}

export default function ValidationAlert({ errors }: { errors: ValidationErrors }) {
  const messages = Object.values(errors);
  if (!messages.length) return null;
  return (
    <div className="validation-alert" role="alert" aria-live="assertive">
      <strong>Please review the following fields:</strong>
      <ul>{messages.map((message, index) => <li key={`${index}-${message}`}>{message}</li>)}</ul>
    </div>
  );
}
