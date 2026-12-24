"use client";

import { createContext, useContext } from "react";

import type { Me } from "@/types";

const MeContext = createContext<Me | null>(null);

export function MeProvider({ me, children }: { me: Me; children: React.ReactNode }) {
  return <MeContext.Provider value={me}>{children}</MeContext.Provider>;
}

export function useMe(): Me {
  const me = useContext(MeContext);
  if (!me) throw new Error("useMe must be used inside the authenticated app");
  return me;
}

/** UI hint only — the backend enforces every permission independently. */
export function useCan() {
  const me = useMe();
  return (permission: string) => me.permissions.includes(permission);
}
