import { statusLabels } from "../lib/format";

export function ActionButton({ children, onClick, className = "button secondary", ...props }) {
  return <button type="button" className={className} onClick={onClick} {...props}>{children}</button>;
}

export function LoadingState({ label, className = "" }) {
  return <div className={"skeleton" + (className ? " " + className : "")} role="status">
    <span className="sr-only">{label}</span>
    <span className="skeleton-bar" aria-hidden="true" />
    <span className="skeleton-bar" aria-hidden="true" />
    <span className="skeleton-bar" aria-hidden="true" />
  </div>;
}

export function Feedback({ kind, title, message, label, action, actionRef, className = "" }) {
  return <div className={kind + (className ? " " + className : "")}>
    <h3>{title}</h3>
    <p role={kind === "error-state" ? "alert" : undefined}>{message}</p>
    {action && <ActionButton ref={actionRef} onClick={action}>{label}</ActionButton>}
  </div>;
}

export function Badge({ status, suffix }) {
  return <span className={"pill " + (status || "")}>
    {(statusLabels[status] || "Unavailable") + (suffix ? " " + suffix : "")}
  </span>;
}

export function EvidenceTable({ labels, caption, captionClass, children }) {
  return <div className="table-scroll" tabIndex={0} role="region" aria-label={caption}>
    <table>
      <caption className={captionClass}>{caption}</caption>
      <thead><tr>{labels.map(label => <th key={label} scope="col">{label}</th>)}</tr></thead>
      <tbody>{children}</tbody>
    </table>
  </div>;
}

export function DataRow({ values }) {
  return <tr>{values.map((value, index) => <td key={index}>{String(value)}</td>)}</tr>;
}

export function Stat({ title, value, detail }) {
  return <div><dt>{title}</dt><dd>{value}{detail && <small>{detail}</small>}</dd></div>;
}
