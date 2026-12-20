"use client";

import * as React from "react";
import Link from "next/link";
import { ArrowRight, Building2, LockKeyhole, ShieldCheck } from "lucide-react";

import { useAuth } from "@/components/auth-provider";
import { Badge } from "@/components/ui/badge";
import { buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { getHealth } from "@/lib/api";

type HealthState = "checking" | "online" | "offline";

export default function HomePage() {
  const { user, organization, isLoading } = useAuth();
  const [healthState, setHealthState] = React.useState<HealthState>("checking");

  React.useEffect(() => {
    let active = true;
    getHealth()
      .then((res) => {
        if (!active) return;
        setHealthState(res.status === "ok" && res.database === "connected" ? "online" : "offline");
      })
      .catch(() => {
        if (!active) return;
        setHealthState("offline");
      });
    return () => {
      active = false;
    };
  }, []);

  return (
    <main className="flex flex-1 flex-col">
      <header className="border-b border-border bg-card">
        <div className="mx-auto flex h-16 max-w-5xl items-center justify-between px-6">
          <Link href="/" className="flex items-center gap-2 font-semibold tracking-tight">
            <ShieldCheck className="h-5 w-5" />
            <span>SecureRAG</span>
          </Link>
          <div className="flex items-center gap-3">
            <Badge
              variant={
                healthState === "online"
                  ? "success"
                  : healthState === "offline"
                    ? "destructive"
                    : "secondary"
              }
            >
              {healthState === "online"
                ? "API connected"
                : healthState === "offline"
                  ? "API unavailable"
                  : "Checking API..."}
            </Badge>
            {!isLoading && user ? (
              <Link href="/dashboard" className={buttonVariants({ size: "sm" })}>
                Dashboard
              </Link>
            ) : (
              <>
                <Link href="/login" className={buttonVariants({ variant: "ghost", size: "sm" })}>
                  Sign in
                </Link>
                <Link href="/register" className={buttonVariants({ size: "sm" })}>
                  Create organization
                </Link>
              </>
            )}
          </div>
        </div>
      </header>

      <section className="mx-auto flex w-full max-w-5xl flex-1 flex-col justify-center px-6 py-16">
        <div className="max-w-2xl space-y-5">
          <Badge variant="outline">Phase 1 Foundation & Authentication</Badge>
          <h1 className="text-4xl font-semibold tracking-tight sm:text-5xl">
            Permission-aware knowledge assistant for multi-tenant teams.
          </h1>
          <p className="text-lg text-muted-foreground">
            Upload internal documents, enforce organization isolation and role-based access
            control inside retrieval queries, and answer questions with verified citations.
          </p>
          <div className="flex flex-wrap gap-3 pt-2">
            {!isLoading && user && organization ? (
              <Link href="/dashboard" className={buttonVariants({ size: "lg" })}>
                Open {organization.name}
                <ArrowRight className="h-4 w-4" />
              </Link>
            ) : (
              <>
                <Link href="/register" className={buttonVariants({ size: "lg" })}>
                  Register your organization
                  <ArrowRight className="h-4 w-4" />
                </Link>
                <Link href="/login" className={buttonVariants({ variant: "outline", size: "lg" })}>
                  Sign in
                </Link>
              </>
            )}
          </div>
        </div>

        <div className="mt-14 grid gap-4 sm:grid-cols-3">
          <Card>
            <CardHeader className="pb-3">
              <Building2 className="h-5 w-5 text-muted-foreground" />
              <CardTitle className="text-base">Tenant Isolation</CardTitle>
              <CardDescription>
                Server-derived organization identity backed by PostgreSQL Row-Level Security.
              </CardDescription>
            </CardHeader>
            <CardContent />
          </Card>
          <Card>
            <CardHeader className="pb-3">
              <LockKeyhole className="h-5 w-5 text-muted-foreground" />
              <CardTitle className="text-base">Role-Based Access</CardTitle>
              <CardDescription>
                Default Organization Admin, HR, Finance, and Employee roles seeded per tenant.
              </CardDescription>
            </CardHeader>
            <CardContent />
          </Card>
          <Card>
            <CardHeader className="pb-3">
              <ShieldCheck className="h-5 w-5 text-muted-foreground" />
              <CardTitle className="text-base">Audited Retrieval</CardTitle>
              <CardDescription>
                Argon2id authentication, strict JWT checks, and sanitized security audit logs.
              </CardDescription>
            </CardHeader>
            <CardContent />
          </Card>
        </div>
      </section>
    </main>
  );
}
