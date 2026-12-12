"use client";

import { useEffect, useState } from "react";
import { format } from "date-fns";
import { Pencil, Plus, Sparkles, Trash2 } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { CategoriesDisplay } from "@/components/ui/categories-display";
import { Checkbox } from "@/components/ui/checkbox";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet";
import { Skeleton } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import { Textarea } from "@/components/ui/textarea";
import { toast } from "@/components/ui/use-toast";
import { DataTable } from "@/components/shared/data-table";
import { EmptyState } from "@/components/self-hosted/empty-state";
import { useApiQuery } from "@/hooks/use-api-query";
import { useAuth } from "@/hooks/use-auth";
import { getErrorMessage } from "@/lib/error-message";
import {
  CategoriesResponse,
  CategorySummary,
  ClassifyResponse,
  Memory,
} from "@/types/api";
import { api } from "@/utils/api";
import { CATEGORIES_ENDPOINTS, MEMORY_ENDPOINTS } from "@/utils/api-endpoints";

const DOT_COLORS = [
  "bg-purple-500",
  "bg-blue-500",
  "bg-green-500",
  "bg-yellow-500",
  "bg-red-500",
  "bg-indigo-500",
  "bg-pink-500",
  "bg-teal-500",
  "bg-orange-500",
  "bg-cyan-500",
];

function getCategoryDotColor(name: string): string {
  let hash = 0;
  for (let i = 0; i < name.length; i++) {
    hash = name.charCodeAt(i) + ((hash << 5) - hash);
  }
  return DOT_COLORS[Math.abs(hash) % DOT_COLORS.length];
}

export default function CategoriesPage() {
  const { isAdmin } = useAuth();
  const [selectedCategory, setSelectedCategory] = useState<string | null>(null);
  const [memories, setMemories] = useState<Memory[]>([]);
  const [isLoadingMemories, setIsLoadingMemories] = useState(false);
  const [selectedMemory, setSelectedMemory] = useState<Memory | null>(null);

  const [isSavingConfig, setIsSavingConfig] = useState(false);
  const [isClassifying, setIsClassifying] = useState(false);

  const [dialogOpen, setDialogOpen] = useState(false);
  const [editingOriginalName, setEditingOriginalName] = useState<string | null>(
    null,
  );
  const [formName, setFormName] = useState("");
  const [formDescription, setFormDescription] = useState("");
  const [isSavingMemoryCats, setIsSavingMemoryCats] = useState(false);

  const { data, isLoading, refetch } = useApiQuery<CategoriesResponse>(
    async () => {
      const res = await api.get<CategoriesResponse>(CATEGORIES_ENDPOINTS.BASE);
      return res.data;
    },
    { errorToast: "Failed to load categories" },
  );

  const loadMemoriesForCategory = async (category: string) => {
    setIsLoadingMemories(true);
    try {
      const res = await api.get(MEMORY_ENDPOINTS.BASE, {
        params: { category, top_k: 1000 },
      });
      const raw = res.data?.results ?? res.data ?? [];
      setMemories(Array.isArray(raw) ? raw : []);
    } catch (error) {
      toast({
        title: "Failed to load memories for category",
        description: getErrorMessage(error),
        variant: "destructive",
      });
      setMemories([]);
    } finally {
      setIsLoadingMemories(false);
    }
  };

  useEffect(() => {
    if (selectedCategory) {
      void loadMemoriesForCategory(selectedCategory);
    } else {
      setMemories([]);
    }
  }, [selectedCategory]);

  const saveCategoriesConfig = async (
    nextAuto: boolean,
    nextCategories: Array<{ name: string; description: string }>,
    successMsg: string,
  ) => {
    setIsSavingConfig(true);
    try {
      await api.put(CATEGORIES_ENDPOINTS.BASE, {
        auto_categorize: nextAuto,
        categories: nextCategories,
      });
      toast({ title: successMsg, variant: "success" });
      await refetch();
    } catch (error) {
      toast({
        title: "Failed to save categories",
        description: getErrorMessage(error),
        variant: "destructive",
      });
    } finally {
      setIsSavingConfig(false);
    }
  };

  const handleToggleAutoCategorize = (checked: boolean) => {
    if (!data) return;
    void saveCategoriesConfig(
      checked,
      data.categories.map((c) => ({
        name: c.name,
        description: c.description,
      })),
      checked
        ? "Auto-categorization enabled"
        : "Auto-categorization disabled",
    );
  };

  const openAddDialog = (prefillName = "") => {
    setEditingOriginalName(null);
    setFormName(prefillName);
    setFormDescription("");
    setDialogOpen(true);
  };

  const openEditDialog = (cat: CategorySummary) => {
    setEditingOriginalName(cat.name);
    setFormName(cat.name);
    setFormDescription(cat.description);
    setDialogOpen(true);
  };

  const handleSaveCategoryDialog = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!data) return;
    const trimmed = formName.trim();
    if (!trimmed) return;

    const current = data.categories.map((c) => ({
      name: c.name,
      description: c.description,
    }));
    let next: Array<{ name: string; description: string }>;

    if (editingOriginalName) {
      next = current.map((c) =>
        c.name === editingOriginalName
          ? { name: trimmed, description: formDescription.trim() }
          : c,
      );
    } else {
      next = [
        ...current,
        { name: trimmed, description: formDescription.trim() },
      ];
    }

    await saveCategoriesConfig(
      data.auto_categorize,
      next,
      editingOriginalName ? "Category updated" : "Category added",
    );
    setDialogOpen(false);
  };

  const handleDeleteCategory = (name: string) => {
    if (!data) return;
    const next = data.categories
      .filter((c) => c.name !== name)
      .map((c) => ({ name: c.name, description: c.description }));
    if (selectedCategory === name) setSelectedCategory(null);
    void saveCategoriesConfig(data.auto_categorize, next, "Category removed");
  };

  const handleClassify = async (onlyUncategorized: boolean) => {
    setIsClassifying(true);
    try {
      const res = await api.post<ClassifyResponse>(
        CATEGORIES_ENDPOINTS.CLASSIFY,
        {
          only_uncategorized: onlyUncategorized,
          limit: 500,
        },
      );
      toast({
        title: "Categorization complete",
        description: `Updated ${res.data.updated} of ${res.data.processed} memories`,
        variant: "success",
      });
      await refetch();
      if (selectedCategory) {
        await loadMemoriesForCategory(selectedCategory);
      }
    } catch (error) {
      toast({
        title: "Categorization failed",
        description: getErrorMessage(error),
        variant: "destructive",
      });
    } finally {
      setIsClassifying(false);
    }
  };

  const handleToggleMemoryCategory = async (
    memory: Memory,
    categoryName: string,
  ) => {
    const current = memory.metadata?.categories ?? [];
    const exists = current.some(
      (c) => c.toLowerCase() === categoryName.toLowerCase(),
    );
    const next = exists
      ? current.filter((c) => c.toLowerCase() !== categoryName.toLowerCase())
      : [...current, categoryName];

    setIsSavingMemoryCats(true);
    try {
      const res = await api.put<{ memory_id: string; categories: string[] }>(
        CATEGORIES_ENDPOINTS.ASSIGN,
        { memory_id: memory.id, categories: next },
      );
      const updatedMemory: Memory = {
        ...memory,
        metadata: {
          ...(memory.metadata ?? {}),
          categories: res.data.categories,
        },
      };
      setSelectedMemory(updatedMemory);
      setMemories((prev) =>
        prev.map((m) => (m.id === memory.id ? updatedMemory : m)),
      );
      void refetch();
    } catch (error) {
      toast({
        title: "Failed to update memory categories",
        description: getErrorMessage(error),
        variant: "destructive",
      });
    } finally {
      setIsSavingMemoryCats(false);
    }
  };

  const memoryColumns = [
    {
      key: "memory" as keyof Memory,
      label: "Content",
      width: 420,
      render: (value: string) => (
        <span className="line-clamp-2 text-sm">{value}</span>
      ),
    },
    {
      key: "metadata" as keyof Memory,
      label: "Categories",
      width: 180,
      render: (value: Memory["metadata"]) => (
        <CategoriesDisplay categories={value?.categories} />
      ),
    },
    { key: "user_id" as keyof Memory, label: "User", width: 100 },
    {
      key: "created_at" as keyof Memory,
      label: "Created",
      width: 120,
      render: (value: string) =>
        value ? format(new Date(value), "MMM d, yyyy") : "--",
    },
  ];

  const categories = data?.categories ?? [];
  const discovered = data?.discovered_categories ?? [];

  return (
    <div className="space-y-6">
      <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-4">
        <div>
          <h1 className="text-xl font-semibold font-fustat">Categories</h1>
          <p className="text-sm text-onSurface-default-secondary mt-1">
            Organize memories into custom domains with automatic LLM tagging.
          </p>
        </div>

        {isAdmin && (
          <div className="flex flex-wrap items-center gap-3">
            <div className="flex items-center gap-2 border border-memBorder-primary rounded-md px-3 py-1.5">
              <Switch
                id="auto-categorize-toggle"
                checked={data?.auto_categorize ?? true}
                disabled={isLoading || isSavingConfig}
                onCheckedChange={handleToggleAutoCategorize}
              />
              <Label
                htmlFor="auto-categorize-toggle"
                className="text-xs cursor-pointer"
              >
                Auto-categorize new
              </Label>
            </div>

            <Button
              variant="outline"
              size="sm"
              disabled={isClassifying || categories.length === 0}
              onClick={() => void handleClassify(true)}
              className="gap-1.5"
            >
              <Sparkles className="size-3.5" />
              {isClassifying ? "Classifying..." : "Classify uncategorized"}
            </Button>

            <Button
              variant="outline"
              size="sm"
              disabled={isClassifying || categories.length === 0}
              onClick={() => void handleClassify(false)}
            >
              Re-classify all
            </Button>

            <Button
              size="sm"
              disabled={isSavingConfig}
              onClick={() => openAddDialog()}
              className="gap-1.5"
            >
              <Plus className="size-3.5" />
              Add Category
            </Button>
          </div>
        )}
      </div>

      {isLoading ? (
        <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
          {[1, 2, 3].map((i) => (
            <Skeleton key={i} className="h-32 w-full rounded-lg" />
          ))}
        </div>
      ) : (
        <>
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
            {categories.map((cat) => {
              const isSelected = selectedCategory === cat.name;
              return (
                <Card
                  key={cat.name}
                  onClick={() =>
                    setSelectedCategory(isSelected ? null : cat.name)
                  }
                  className={`border-memBorder-primary cursor-pointer transition-colors hover:border-onSurface-default-tertiary ${
                    isSelected ? "ring-1 ring-primary bg-surface-default-secondary/50" : ""
                  }`}
                >
                  <CardHeader className="pb-2 flex flex-row items-start justify-between space-y-0">
                    <div className="flex items-center gap-2 min-w-0">
                      <div
                        className={`size-2.5 rounded-full shrink-0 ${getCategoryDotColor(cat.name)}`}
                      />
                      <CardTitle className="text-sm truncate">
                        {cat.name}
                      </CardTitle>
                    </div>
                    <div className="flex items-center gap-1 shrink-0">
                      <Badge variant="secondary">{cat.count}</Badge>
                      {isAdmin && (
                        <>
                          <Button
                            variant="ghost"
                            size="icon"
                            className="size-7"
                            onClick={(e) => {
                              e.stopPropagation();
                              openEditDialog(cat);
                            }}
                          >
                            <Pencil className="size-3.5" />
                          </Button>
                          <Button
                            variant="ghost"
                            size="icon"
                            className="size-7 text-onSurface-danger-primary"
                            onClick={(e) => {
                              e.stopPropagation();
                              handleDeleteCategory(cat.name);
                            }}
                          >
                            <Trash2 className="size-3.5" />
                          </Button>
                        </>
                      )}
                    </div>
                  </CardHeader>
                  <CardContent>
                    <p className="text-xs text-onSurface-default-tertiary line-clamp-2">
                      {cat.description || "No description"}
                    </p>
                  </CardContent>
                </Card>
              );
            })}

            <Card
              onClick={() =>
                setSelectedCategory(
                  selectedCategory === "__uncategorized__"
                    ? null
                    : "__uncategorized__",
                )
              }
              className={`border-memBorder-primary border-dashed cursor-pointer transition-colors hover:border-onSurface-default-tertiary ${
                selectedCategory === "__uncategorized__"
                  ? "ring-1 ring-primary bg-surface-default-secondary/50"
                  : ""
              }`}
            >
              <CardHeader className="pb-2 flex flex-row items-center justify-between space-y-0">
                <CardTitle className="text-sm text-onSurface-default-secondary">
                  Uncategorized
                </CardTitle>
                <Badge variant="outline">
                  {data?.uncategorized_count ?? 0}
                </Badge>
              </CardHeader>
              <CardContent>
                <p className="text-xs text-onSurface-default-tertiary">
                  Memories without any category tag yet.
                </p>
              </CardContent>
            </Card>
          </div>

          {discovered.length > 0 && (
            <Card className="border-memBorder-primary">
              <CardHeader className="pb-2">
                <CardTitle className="text-sm">
                  Tags found in existing memories
                </CardTitle>
              </CardHeader>
              <CardContent className="flex flex-wrap gap-2">
                {discovered.map((tag) => (
                  <div
                    key={tag.name}
                    className="inline-flex items-center gap-2 border border-memBorder-primary rounded-md px-2.5 py-1 text-xs"
                  >
                    <button
                      type="button"
                      onClick={() => setSelectedCategory(tag.name)}
                      className="hover:underline"
                    >
                      {tag.name} ({tag.count})
                    </button>
                    {isAdmin && (
                      <button
                        type="button"
                        onClick={() => openAddDialog(tag.name)}
                        className="text-onSurface-default-tertiary hover:text-onSurface-default-primary"
                        title="Promote to configured category"
                      >
                        <Plus className="size-3" />
                      </button>
                    )}
                  </div>
                ))}
              </CardContent>
            </Card>
          )}

          {selectedCategory && (
            <div className="space-y-3">
              <div className="flex items-center justify-between">
                <h2 className="text-sm font-medium">
                  {selectedCategory === "__uncategorized__"
                    ? "Uncategorized memories"
                    : `Memories in "${selectedCategory}"`}{" "}
                  ({memories.length})
                </h2>
                <Button
                  variant="ghost"
                  size="sm"
                  onClick={() => setSelectedCategory(null)}
                >
                  Clear filter
                </Button>
              </div>

              {isLoadingMemories ? (
                <Skeleton className="h-40 w-full rounded-lg" />
              ) : memories.length === 0 ? (
                <EmptyState
                  title="No memories in this category"
                  description="Assign categories to memories or run auto-classification."
                />
              ) : (
                <Card className="border-memBorder-primary overflow-hidden">
                  <DataTable
                    data={memories}
                    columns={memoryColumns}
                    getRowKey={(row) => row.id}
                    onRowClick={(row) => setSelectedMemory(row)}
                  />
                </Card>
              )}
            </div>
          )}
        </>
      )}

      <Dialog open={dialogOpen} onOpenChange={setDialogOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>
              {editingOriginalName ? "Edit Category" : "Add Category"}
            </DialogTitle>
          </DialogHeader>
          <form onSubmit={handleSaveCategoryDialog} className="space-y-4">
            <div className="space-y-1.5">
              <Label htmlFor="cat-name">Name</Label>
              <Input
                id="cat-name"
                value={formName}
                onChange={(e) => setFormName(e.target.value)}
                placeholder="e.g. Architecture"
                required
                maxLength={64}
              />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="cat-desc">
                Description (helps the LLM classify accurately)
              </Label>
              <Textarea
                id="cat-desc"
                value={formDescription}
                onChange={(e) => setFormDescription(e.target.value)}
                placeholder="What kinds of facts belong in this category..."
                rows={3}
                maxLength={256}
              />
            </div>
            <div className="flex justify-end gap-2">
              <Button
                type="button"
                variant="outline"
                onClick={() => setDialogOpen(false)}
              >
                Cancel
              </Button>
              <Button type="submit" disabled={isSavingConfig}>
                {isSavingConfig ? "Saving..." : "Save"}
              </Button>
            </div>
          </form>
        </DialogContent>
      </Dialog>

      <Sheet
        open={!!selectedMemory}
        onOpenChange={(open) => {
          if (!open) setSelectedMemory(null);
        }}
      >
        <SheetContent className="sm:max-w-md">
          <SheetHeader>
            <SheetTitle>Assign Categories</SheetTitle>
            <SheetDescription className="sr-only">
              Toggle categories for this memory
            </SheetDescription>
          </SheetHeader>
          {selectedMemory && (
            <div className="mt-6 space-y-4">
              <div className="space-y-1">
                <Label className="text-xs text-onSurface-default-tertiary">
                  Memory
                </Label>
                <p className="text-sm">{selectedMemory.memory}</p>
              </div>
              <div className="space-y-2">
                <Label className="text-xs text-onSurface-default-tertiary">
                  Categories
                </Label>
                <div className="space-y-2">
                  {categories.map((cat) => {
                    const active = (
                      selectedMemory.metadata?.categories ?? []
                    ).some((c) => c.toLowerCase() === cat.name.toLowerCase());
                    return (
                      <div key={cat.name} className="flex items-center gap-2">
                        <Checkbox
                          id={`sheet-cat-${cat.name}`}
                          checked={active}
                          disabled={isSavingMemoryCats}
                          onCheckedChange={() =>
                            void handleToggleMemoryCategory(
                              selectedMemory,
                              cat.name,
                            )
                          }
                        />
                        <Label
                          htmlFor={`sheet-cat-${cat.name}`}
                          className="text-sm font-normal cursor-pointer"
                        >
                          {cat.name}
                        </Label>
                      </div>
                    );
                  })}
                </div>
              </div>
            </div>
          )}
        </SheetContent>
      </Sheet>
    </div>
  );
}
