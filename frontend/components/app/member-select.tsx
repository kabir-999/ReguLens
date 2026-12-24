"use client";

import useSWR from "swr";

import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import type { Member } from "@/types";

export function useMembers() {
  return useSWR<{ members: Member[] }>("/api/organization");
}

export function MemberSelect({ value, onChange, id, placeholder = "Unassigned" }: { value: string; onChange: (v: string) => void; id?: string; placeholder?: string }) {
  const { data } = useMembers();
  return (
    <Select value={value || "none"} onValueChange={(v) => onChange(v === "none" ? "" : v)}>
      <SelectTrigger id={id} aria-label="Assignee"><SelectValue placeholder={placeholder} /></SelectTrigger>
      <SelectContent>
        <SelectItem value="none">{placeholder}</SelectItem>
        {data?.members.map((m) => <SelectItem key={m.user_id} value={m.user_id}>{m.full_name} · {m.role_name}</SelectItem>)}
      </SelectContent>
    </Select>
  );
}
