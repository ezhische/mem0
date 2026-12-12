"use client";

import { useEffect, useRef, useState } from "react";
import { RefreshCw } from "lucide-react";
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { EmptyState } from "@/components/self-hosted/empty-state";
import { useApiQuery } from "@/hooks/use-api-query";
import { useAuth } from "@/hooks/use-auth";
import { AnalyticsResponse } from "@/types/api";
import { api } from "@/utils/api";
import { ANALYTICS_ENDPOINTS } from "@/utils/api-endpoints";

const DAY_OPTIONS = [
  { value: "7", label: "Last 7 days" },
  { value: "30", label: "Last 30 days" },
  { value: "90", label: "Last 90 days" },
];

const SCOPE_OPTIONS: Array<{ value: "all" | "api_keys"; label: string }> = [
  { value: "all", label: "All requests" },
  { value: "api_keys", label: "API keys & MCP" },
];

function shortDate(isoDate: string): string {
  return isoDate.slice(5);
}

export default function AnalyticsPage() {
  const { isAdmin, isLoading: isAuthLoading } = useAuth();
  const [days, setDays] = useState("30");
  const [scope, setScope] = useState<"all" | "api_keys">("all");

  const { data, isLoading, refetch } = useApiQuery<AnalyticsResponse>(
    async () => {
      const res = await api.get<AnalyticsResponse>(ANALYTICS_ENDPOINTS.BASE, {
        params: { days: Number(days), scope },
      });
      return res.data;
    },
    {
      enabled: !isAuthLoading && isAdmin,
      errorToast: "Failed to load analytics",
    },
  );

  const prevQueryKeyRef = useRef(`${days}:${scope}`);
  useEffect(() => {
    const key = `${days}:${scope}`;
    if (prevQueryKeyRef.current === key) return;
    prevQueryKeyRef.current = key;
    if (!isAuthLoading && isAdmin) {
      void refetch();
    }
  }, [days, scope, isAuthLoading, isAdmin, refetch]);

  if (!isAuthLoading && !isAdmin) {
    return (
      <div className="space-y-4">
        <h1 className="text-xl font-semibold font-fustat">Analytics</h1>
        <EmptyState
          title="Admin access required"
          description="Only admin accounts can view server-wide request and memory analytics."
          image="requests"
        />
      </div>
    );
  }

  const summary = data?.summary;

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold font-fustat">Analytics</h1>
          <p className="text-sm text-onSurface-default-secondary mt-1">
            Memory growth, API operations, latency, and top entities.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Select value={days} onValueChange={setDays}>
            <SelectTrigger className="w-36">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {DAY_OPTIONS.map((opt) => (
                <SelectItem key={opt.value} value={opt.value}>
                  {opt.label}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>

          <Select value={scope} onValueChange={(val) => setScope(val as "all" | "api_keys")}>
            <SelectTrigger className="w-40">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {SCOPE_OPTIONS.map((opt) => (
                <SelectItem key={opt.value} value={opt.value}>
                  {opt.label}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>

          <Button
            variant="outline"
            size="sm"
            onClick={() => void refetch()}
            disabled={isLoading}
            className="gap-1.5"
          >
            <RefreshCw
              className={`size-3.5 ${isLoading ? "animate-spin" : ""}`}
            />
            Refresh
          </Button>
        </div>
      </div>

      {isLoading || !summary ? (
        <div className="space-y-4">
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
            {[1, 2, 3, 4].map((i) => (
              <Skeleton key={i} className="h-24 w-full rounded-lg" />
            ))}
          </div>
          <Skeleton className="h-64 w-full rounded-lg" />
        </div>
      ) : (
        <>
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
            <Card className="border-memBorder-primary">
              <CardContent className="p-4">
                <p className="text-xs text-onSurface-default-tertiary">
                  Total Operations
                </p>
                <p className="text-2xl font-semibold mt-1">
                  {summary.total_requests.toLocaleString()}
                </p>
                <p className="text-xs text-onSurface-default-tertiary mt-1">
                  {summary.error_requests.toLocaleString()} errors (4xx/5xx)
                </p>
              </CardContent>
            </Card>

            <Card className="border-memBorder-primary">
              <CardContent className="p-4">
                <p className="text-xs text-onSurface-default-tertiary">
                  Avg Latency
                </p>
                <p className="text-2xl font-semibold mt-1">
                  {summary.avg_latency_ms}ms
                </p>
                <p className="text-xs text-onSurface-default-tertiary mt-1">
                  p95: {summary.p95_latency_ms}ms
                </p>
              </CardContent>
            </Card>

            <Card className="border-memBorder-primary">
              <CardContent className="p-4">
                <p className="text-xs text-onSurface-default-tertiary">
                  Success Rate
                </p>
                <p className="text-2xl font-semibold mt-1">
                  {summary.success_rate}%
                </p>
                <p className="text-xs text-onSurface-default-tertiary mt-1">
                  Over the last {data.days} days
                </p>
              </CardContent>
            </Card>

            <Card className="border-memBorder-primary">
              <CardContent className="p-4">
                <p className="text-xs text-onSurface-default-tertiary">
                  Stored Memories
                </p>
                <p className="text-2xl font-semibold mt-1">
                  {summary.total_memories.toLocaleString()}
                </p>
                <p className="text-xs text-onSurface-default-tertiary mt-1">
                  {summary.unique_users} users · {summary.unique_agents} agents ·{" "}
                  {summary.unique_runs} runs
                </p>
              </CardContent>
            </Card>
          </div>

          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            <Card className="border-memBorder-primary">
              <CardHeader className="pb-2">
                <CardTitle className="text-sm">Operations over time</CardTitle>
              </CardHeader>
              <CardContent className="p-4">
                <div className="h-[220px] w-full">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={data.operations_by_day}>
                      <CartesianGrid strokeDasharray="3 3" opacity={0.2} />
                      <XAxis
                        dataKey="date"
                        tickFormatter={shortDate}
                        tick={{ fontSize: 11 }}
                      />
                      <YAxis allowDecimals={false} tick={{ fontSize: 11 }} />
                      <Tooltip />
                      <Bar
                        dataKey="total"
                        name="Requests"
                        fill="#7c3aed"
                        radius={[3, 3, 0, 0]}
                      />
                      <Bar
                        dataKey="errors"
                        name="Errors"
                        fill="#ef4444"
                        radius={[3, 3, 0, 0]}
                      />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              </CardContent>
            </Card>

            <Card className="border-memBorder-primary">
              <CardHeader className="pb-2">
                <CardTitle className="text-sm">Memories added over time</CardTitle>
              </CardHeader>
              <CardContent className="p-4">
                <div className="h-[220px] w-full">
                  <ResponsiveContainer width="100%" height="100%">
                    <AreaChart data={data.memories_by_day}>
                      <CartesianGrid strokeDasharray="3 3" opacity={0.2} />
                      <XAxis
                        dataKey="date"
                        tickFormatter={shortDate}
                        tick={{ fontSize: 11 }}
                      />
                      <YAxis allowDecimals={false} tick={{ fontSize: 11 }} />
                      <Tooltip />
                      <Area
                        type="monotone"
                        dataKey="count"
                        name="Memories"
                        stroke="#7c3aed"
                        fill="#7c3aed"
                        fillOpacity={0.18}
                      />
                    </AreaChart>
                  </ResponsiveContainer>
                </div>
              </CardContent>
            </Card>
          </div>

          <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
            <Card className="border-memBorder-primary lg:col-span-2">
              <CardHeader className="pb-2">
                <CardTitle className="text-sm">Top Endpoints</CardTitle>
              </CardHeader>
              <CardContent className="p-4">
                {data.top_endpoints.length === 0 ? (
                  <p className="text-xs text-onSurface-default-tertiary">
                    No logged requests in this window.
                  </p>
                ) : (
                  <div className="overflow-x-auto">
                    <table className="w-full text-sm">
                      <thead>
                        <tr className="border-b border-memBorder-primary text-xs text-onSurface-default-tertiary">
                          <th className="text-left py-2 pr-3 font-medium">
                            Endpoint
                          </th>
                          <th className="text-right py-2 px-3 font-medium">
                            Requests
                          </th>
                          <th className="text-right py-2 px-3 font-medium">
                            Errors
                          </th>
                          <th className="text-right py-2 pl-3 font-medium">
                            Avg Latency
                          </th>
                        </tr>
                      </thead>
                      <tbody>
                        {data.top_endpoints.map((ep) => (
                          <tr
                            key={`${ep.method}:${ep.path}`}
                            className="border-b border-memBorder-primary/50 last:border-0"
                          >
                            <td className="py-2 pr-3 font-mono text-xs">
                              <Badge variant="outline" className="mr-2">
                                {ep.method}
                              </Badge>
                              {ep.path}
                            </td>
                            <td className="py-2 px-3 text-right">
                              {ep.count.toLocaleString()}
                            </td>
                            <td className="py-2 px-3 text-right">
                              {ep.errors}
                            </td>
                            <td className="py-2 pl-3 text-right text-onSurface-default-secondary">
                              {ep.avg_latency_ms}ms
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </CardContent>
            </Card>

            <div className="space-y-4">
              <Card className="border-memBorder-primary">
                <CardHeader className="pb-2">
                  <CardTitle className="text-sm">Top Entities</CardTitle>
                </CardHeader>
                <CardContent className="p-4 space-y-2">
                  {data.top_entities.length === 0 ? (
                    <p className="text-xs text-onSurface-default-tertiary">
                      No entities found.
                    </p>
                  ) : (
                    data.top_entities.map((entity) => (
                      <div
                        key={`${entity.type}:${entity.id}`}
                        className="flex items-center justify-between text-xs"
                      >
                        <div className="flex items-center gap-2 min-w-0">
                          <Badge variant="outline" className="capitalize">
                            {entity.type}
                          </Badge>
                          <span className="font-mono truncate">{entity.id}</span>
                        </div>
                        <span className="font-medium shrink-0 ml-2">
                          {entity.total_memories}
                        </span>
                      </div>
                    ))
                  )}
                </CardContent>
              </Card>

              <Card className="border-memBorder-primary">
                <CardHeader className="pb-2">
                  <CardTitle className="text-sm">Status & Auth</CardTitle>
                </CardHeader>
                <CardContent className="p-4 space-y-3">
                  <div className="flex flex-wrap gap-2">
                    {data.status_breakdown.map((item) => (
                      <Badge key={item.label} variant="outline">
                        {item.label}: {item.count}
                      </Badge>
                    ))}
                  </div>
                  <div className="flex flex-wrap gap-2">
                    {data.auth_breakdown.map((item) => (
                      <Badge key={item.label} variant="secondary">
                        {item.label}: {item.count}
                      </Badge>
                    ))}
                  </div>
                </CardContent>
              </Card>
            </div>
          </div>
        </>
      )}
    </div>
  );
}
