import type { ReactNode } from "react";
import { PageHeader } from "@/components/ui";
import { UploadForm } from "@/components/UploadForm";

export const metadata = { title: "New inspection" };

export default function UploadPage(): ReactNode {
  return (
    <div>
      <PageHeader
        eyebrow="New inspection"
        title="Pair a source with what was published"
        description="Upload the authored document and its exported PDF. The pipeline records exact evidence for every check it can run — and marks the rest as not tested."
      />
      <UploadForm />
    </div>
  );
}
