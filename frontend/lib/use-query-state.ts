"use client";

import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useCallback } from "react";

/** URL-backed filter state so filtered views are shareable and survive reloads. */
export function useQueryState() {
  const params = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();

  const get = useCallback((k: string) => params.get(k) ?? "", [params]);
  const getAll = useCallback((k: string) => params.getAll(k), [params]);

  const set = useCallback(
    (updates: Record<string, string | string[] | null | undefined>, resetPage = true) => {
      const sp = new URLSearchParams(params.toString());
      for (const [k, v] of Object.entries(updates)) {
        sp.delete(k);
        if (Array.isArray(v)) v.filter(Boolean).forEach((x) => sp.append(k, x));
        else if (v) sp.set(k, v);
      }
      if (resetPage && !("page" in updates)) sp.delete("page");
      const s = sp.toString();
      router.replace(s ? `${pathname}?${s}` : pathname, { scroll: false });
    },
    [params, pathname, router],
  );

  return { params, get, getAll, set };
}
