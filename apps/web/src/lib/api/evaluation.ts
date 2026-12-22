import { api } from "./client";
import {
  reportListSchema,
  reportSchema,
  type Report,
  type ReportListItem,
} from "./evaluation-schemas";

/** 404 means "not available for this user" (the API hides the dashboard). */
export async function listEvaluationReports(signal?: AbortSignal): Promise<ReportListItem[]> {
  const body = await api.request({
    path: "/evaluation/reports",
    schema: reportListSchema,
    signal,
  });
  return body.reports;
}

export function getEvaluationReport(runId: string, signal?: AbortSignal): Promise<Report> {
  return api.request({
    path: `/evaluation/reports/${encodeURIComponent(runId)}`,
    schema: reportSchema,
    signal,
  });
}
