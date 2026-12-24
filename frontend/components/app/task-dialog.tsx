"use client";

import { zodResolver } from "@hookform/resolvers/zod";
import { Loader2 } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { Controller, useForm } from "react-hook-form";
import { toast } from "sonner";
import { z } from "zod";

import { MemberSelect } from "@/components/app/member-select";
import { FieldError } from "@/components/shared/field-error";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle, DialogTrigger } from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import { api, ApiError } from "@/lib/api";

const schema = z.object({
  title: z.string().trim().min(3, "At least 3 characters").max(300),
  description: z.string().max(10000),
  priority: z.enum(["low", "medium", "high", "critical"]),
  assignee_id: z.string(),
  due_date: z.string(),
});
type Values = z.infer<typeof schema>;

export function CreateTaskDialog({
  trigger,
  defaults,
  onCreated,
}: {
  trigger: React.ReactNode;
  defaults?: Partial<Values> & { change_id?: string; obligation_id?: string };
  onCreated?: (id: string) => void;
}) {
  const [open, setOpen] = useState(false);
  const router = useRouter();
  const { register, handleSubmit, control, formState, reset } = useForm<Values>({
    resolver: zodResolver(schema),
    defaultValues: { title: defaults?.title ?? "", description: defaults?.description ?? "", priority: defaults?.priority ?? "medium", assignee_id: "", due_date: "" },
  });
  const submit = async (v: Values) => {
    try {
      const t = await api<{ id: string }>("/api/tasks", {
        method: "POST",
        body: { ...v, assignee_id: v.assignee_id || null, due_date: v.due_date || null, change_id: defaults?.change_id, obligation_id: defaults?.obligation_id },
      });
      toast.success("Task created", { action: { label: "Open", onClick: () => router.push(`/app/tasks/${t.id}`) } });
      setOpen(false);
      reset();
      onCreated?.(t.id);
    } catch (e) {
      toast.error(e instanceof ApiError ? e.message : "Could not create task");
    }
  };
  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>{trigger}</DialogTrigger>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>New compliance task</DialogTitle>
          <DialogDescription>{defaults?.change_id ? "Linked to the regulatory change." : defaults?.obligation_id ? "Linked to the obligation." : "Track a compliance action for your organization."}</DialogDescription>
        </DialogHeader>
        <form id="task-form" onSubmit={handleSubmit(submit)} className="space-y-4" noValidate>
          <div className="space-y-1.5">
            <Label htmlFor="t-title">Title</Label>
            <Input id="t-title" {...register("title")} />
            <FieldError message={formState.errors.title?.message} />
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="t-desc">Description</Label>
            <Textarea id="t-desc" rows={4} {...register("description")} />
          </div>
          <div className="grid gap-4 sm:grid-cols-3">
            <div className="space-y-1.5">
              <Label htmlFor="t-pri">Priority</Label>
              <Controller control={control} name="priority" render={({ field }) => (
                <Select value={field.value} onValueChange={field.onChange}>
                  <SelectTrigger id="t-pri"><SelectValue /></SelectTrigger>
                  <SelectContent>{["low", "medium", "high", "critical"].map((p) => <SelectItem key={p} value={p}>{p[0].toUpperCase() + p.slice(1)}</SelectItem>)}</SelectContent>
                </Select>
              )} />
            </div>
            <div className="space-y-1.5 sm:col-span-2">
              <Label htmlFor="t-assignee">Assignee</Label>
              <Controller control={control} name="assignee_id" render={({ field }) => <MemberSelect id="t-assignee" value={field.value} onChange={field.onChange} />} />
            </div>
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="t-due">Internal deadline</Label>
            <Input id="t-due" type="date" {...register("due_date")} />
          </div>
        </form>
        <DialogFooter>
          <Button variant="outline" onClick={() => setOpen(false)}>Cancel</Button>
          <Button type="submit" form="task-form" disabled={formState.isSubmitting}>{formState.isSubmitting && <Loader2 className="size-4 animate-spin" />}Create task</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
