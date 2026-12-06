import { CaseWorkspace } from "@/components/workspace/CaseWorkspace";

interface WorkspacePageProps {
  readonly params: Promise<{ caseId: string }>;
}

export default async function WorkspacePage({ params }: WorkspacePageProps) {
  const { caseId } = await params;
  return <CaseWorkspace caseId={caseId} />;
}
