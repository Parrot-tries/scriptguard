import type { ReactNode } from "react";
import { AnalysisView } from "@/components/AnalysisView";

export default async function AnalysisPage({ params }: { params: Promise<{ id: string }> }): Promise<ReactNode> {
  const { id } = await params;
  return <AnalysisView id={id} />;
}
