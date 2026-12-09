import { apiRequest } from "./client";
import type { HealthStatus } from "../types/health";

export function fetchBackendHealth(): Promise<HealthStatus> {
  return apiRequest<HealthStatus>("/api/v1/health");
}
