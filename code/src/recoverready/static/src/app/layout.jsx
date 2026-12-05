import "./system.css";
import "./styles.css";

export const metadata = {
  title: "RecoverReady · Field Report",
  description: "Plan recovery and validate synthetic rehearsals.",
};

export const viewport = { width: "device-width", initialScale: 1, themeColor: "#3c2820" };

export default function Layout({ children }) {
  return <html lang="en"><body>{children}</body></html>;
}
