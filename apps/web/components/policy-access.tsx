"use client";

import { createContext, useContext, type ReactNode } from "react";

const PolicyAccessContext = createContext(false);

/**
 * Tells run pages whether the signed-in account may read the operator's current concurrency
 * policy (platform admins only). The workspace layout sets it from the session on the server;
 * it defaults to false so a missing provider asks for less, never more.
 */
export function PolicyAccessProvider({
  canReadCurrentPolicy,
  children,
}: {
  canReadCurrentPolicy: boolean;
  children: ReactNode;
}) {
  return (
    <PolicyAccessContext.Provider value={canReadCurrentPolicy}>
      {children}
    </PolicyAccessContext.Provider>
  );
}

export function useCanReadCurrentPolicy() {
  return useContext(PolicyAccessContext);
}
