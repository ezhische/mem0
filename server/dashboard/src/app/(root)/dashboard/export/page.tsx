"use client";

import { useCallback, useEffect, useState } from "react";
import { Download, RefreshCw } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { toast } from "@/components/ui/use-toast";
import { useAuth } from "@/hooks/use-auth";
import { getErrorMessage } from "@/lib/error-message";
import { ExportJsonPayload } from "@/types/api";
import { api } from "@/utils/api";
import { EXPORT_ENDPOINTS } from "@/utils/api-endpoints";

type ExportFormat = "json" | "jsonl" | "csv";

const FORMAT_OPTIONS: Array<{ value: ExportFormat; label: string }> = [
  { value: "json", label: "JSON" },
  { value: "jsonl", label: "JSONL" },
  { value: "csv", label: "CSV" },
];

const LIMIT_OPTIONS = ["1000", "10000", "50000"];

function parseFilename(headerValue?: string, fallback?: string): string {
  if (headerValue) {
    const match = /filename="?([^"]+)"?/.exec(headerValue);
    if (match?.[1]) return match[1];
  }
  return fallback || "mem0-export.json";
}

export default function ExportPage() {
  const { isAdmin } = useAuth();
  const [format, setFormat] = useState<ExportFormat>("json");
  const [userId, setUserId] = useState("");
  const [agentId, setAgentId] = useState("");
  const [runId, setRunId] = useState("");
  const [limit, setLimit] = useState("10000");
  const [showExpired, setShowExpired] = useState(false);

  const [previewText, setPreviewText] = useState<string>("");
  const [previewTotal, setPreviewTotal] = useState<number | null>(null);
  const [isLoadingPreview, setIsLoadingPreview] = useState(false);
  const [isExporting, setIsExporting] = useState(false);

  const buildFilterParams = useCallback(() => {
    const params: Record<string, string | number | boolean> = {
      show_expired: showExpired,
    };
    if (userId.trim()) params.user_id = userId.trim();
    if (agentId.trim()) params.agent_id = agentId.trim();
    if (runId.trim()) params.run_id = runId.trim();
    return params;
  }, [userId, agentId, runId, showExpired]);

  const loadPreview = useCallback(async () => {
    const hasFilter = Boolean(userId.trim() || agentId.trim() || runId.trim());
    if (!isAdmin && !hasFilter) {
      setPreviewText("");
      setPreviewTotal(null);
      return;
    }

    setIsLoadingPreview(true);
    try {
      const filterParams = buildFilterParams();
      if (format === "json") {
        const res = await api.get<ExportJsonPayload>(EXPORT_ENDPOINTS.BASE, {
          params: { ...filterParams, format: "json", limit: 5, download: false },
        });
        setPreviewTotal(res.data?.total ?? 0);
        setPreviewText(JSON.stringify(res.data, null, 2));
      } else {
        const res = await api.get<string>(EXPORT_ENDPOINTS.BASE, {
          params: { ...filterParams, format, limit: 5, download: false },
          responseType: "text",
          transformResponse: [(data) => data],
        });
        const text = typeof res.data === "string" ? res.data : String(res.data ?? "");
        const lines = text.trim() ? text.trim().split("\n") : [];
        const rowCount = format === "csv" ? Math.max(0, lines.length - 1) : lines.length;
        setPreviewTotal(rowCount);
        setPreviewText(text || "(empty)");
      }
    } catch (error) {
      setPreviewTotal(null);
      setPreviewText(`Error loading preview: ${getErrorMessage(error)}`);
    } finally {
      setIsLoadingPreview(false);
    }
  }, [buildFilterParams, format, isAdmin, userId, agentId, runId]);

  useEffect(() => {
    void loadPreview();
  }, [loadPreview]);

  const handleExport = async () => {
    setIsExporting(true);
    try {
      const res = await api.get<Blob>(EXPORT_ENDPOINTS.BASE, {
        params: {
          ...buildFilterParams(),
          format,
          limit: Number(limit),
          download: true,
        },
        responseType: "blob",
      });

      const disposition = res.headers?.["content-disposition"] as
        | string
        | undefined;
      const filename = parseFilename(disposition, `mem0-export.${format}`);
      const url = window.URL.createObjectURL(res.data);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = filename;
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      window.URL.revokeObjectURL(url);

      toast({
        title: "Export ready",
        description: `Downloaded ${filename}`,
        variant: "success",
      });
    } catch (error) {
      toast({
        title: "Export failed",
        description: getErrorMessage(error),
        variant: "destructive",
      });
    } finally {
      setIsExporting(false);
    }
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-semibold font-fustat">Export</h1>
        <p className="text-sm text-onSurface-default-secondary mt-1">
          Download stored memories in JSON, JSONL, or CSV format.
        </p>
      </div>

      <Card className="border-memBorder-primary">
        <CardHeader>
          <CardTitle className="text-sm">Export Options</CardTitle>
        </CardHeader>
        <CardContent className="space-y-5">
          <div className="space-y-2">
            <Label>Format</Label>
            <div className="flex flex-wrap gap-2">
              {FORMAT_OPTIONS.map((opt) => (
                <Button
                  key={opt.value}
                  type="button"
                  variant={format === opt.value ? "default" : "outline"}
                  size="sm"
                  onClick={() => setFormat(opt.value)}
                >
                  {opt.label}
                </Button>
              ))}
            </div>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
            <div className="space-y-1.5">
              <Label htmlFor="export-user-id" className="text-xs">
                User ID (optional)
              </Label>
              <Input
                id="export-user-id"
                placeholder="e.g. default"
                value={userId}
                onChange={(e) => setUserId(e.target.value)}
              />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="export-agent-id" className="text-xs">
                Agent ID (optional)
              </Label>
              <Input
                id="export-agent-id"
                placeholder="e.g. assistant"
                value={agentId}
                onChange={(e) => setAgentId(e.target.value)}
              />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="export-run-id" className="text-xs">
                Run ID (optional)
              </Label>
              <Input
                id="export-run-id"
                placeholder="e.g. session-1"
                value={runId}
                onChange={(e) => setRunId(e.target.value)}
              />
            </div>
            <div className="space-y-1.5">
              <Label className="text-xs">Max Rows</Label>
              <Select value={limit} onValueChange={setLimit}>
                <SelectTrigger>
                  <SelectValue />
                </SelectTrigger>
                <SelectContent>
                  {LIMIT_OPTIONS.map((val) => (
                    <SelectItem key={val} value={val}>
                      {Number(val).toLocaleString()}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
          </div>

          <div className="flex items-center gap-2">
            <Checkbox
              id="export-show-expired"
              checked={showExpired}
              onCheckedChange={(checked) => setShowExpired(checked === true)}
            />
            <Label htmlFor="export-show-expired" className="text-sm font-normal">
              Include expired memories
            </Label>
          </div>

          {!isAdmin && !userId.trim() && !agentId.trim() && !runId.trim() && (
            <p className="text-xs text-onSurface-default-tertiary">
              Non-admin accounts must specify at least one User, Agent, or Run ID
              filter to export memories.
            </p>
          )}

          <div className="space-y-2">
            <div className="flex items-center justify-between">
              <Label>
                Sample output (up to 5 rows
                {previewTotal !== null ? `, sample count: ${previewTotal}` : ""})
              </Label>
              <Button
                type="button"
                variant="ghost"
                size="sm"
                onClick={() => void loadPreview()}
                disabled={isLoadingPreview}
                className="gap-1.5 h-7"
              >
                <RefreshCw
                  className={`size-3.5 ${isLoadingPreview ? "animate-spin" : ""}`}
                />
                Refresh preview
              </Button>
            </div>
            <Card className="border-memBorder-primary bg-surface-default-secondary">
              <CardContent className="p-3">
                <pre className="text-xs text-onSurface-default-secondary font-mono whitespace-pre-wrap max-h-72 overflow-auto">
                  {isLoadingPreview
                    ? "Loading preview..."
                    : previewText || "Specify a filter to preview memories."}
                </pre>
              </CardContent>
            </Card>
          </div>

          <Button
            type="button"
            onClick={() => void handleExport()}
            disabled={isExporting}
            className="gap-2"
          >
            <Download className="size-4" />
            {isExporting ? "Exporting..." : `Export ${format.toUpperCase()}`}
          </Button>
        </CardContent>
      </Card>
    </div>
  );
}
