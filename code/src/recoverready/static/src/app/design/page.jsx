import { notFound } from "next/navigation";
import DesignSystem from "../../components/DesignSystem";

export const metadata = { title: "RecoverReady · Design system" };

export default function Page() {
  if (process.env.NODE_ENV === "production") notFound();
  return <DesignSystem />;
}
