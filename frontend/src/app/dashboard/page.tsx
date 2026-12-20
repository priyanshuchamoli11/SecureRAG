"use client";

import * as React from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import {
  FileText,
  LogOut,
  MessageSquareText,
  ScrollText,
  ShieldCheck,
  Users,
} from "lucide-react";

import { useAuth } from "@/components/auth-provider";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";

export default function DashboardPage() {
  const router = useRouter();
  const { user, organization, isLoading, logout } = useAuth();

  React.useEffect(() => {
    if (!isLoading && !user) {
      router.replace("/login");
    }
  }, [isLoading, user, router]);

  function handleLogout() {
    logout();
    router.push("/login");
  }

  if (isLoading || !user || !organization) {
    return (
      <main className="flex flex-1 items-center justify-center p-8 text-sm text-muted-foreground">
        Loading workspace...
      </main>
    );
  }

  return (
    <main className="flex flex-1 flex-col">
      <header className="border-b border-border bg-card">
        <div className="mx-auto flex h-16 max-w-5xl items-center justify-between px-6">
          <Link href="/dashboard" className="flex items-center gap-2 font-semibold tracking-tight">
            <ShieldCheck className="h-5 w-5" />
            <span>SecureRAG</span>
            <Badge variant="outline" className="ml-2 font-normal">
              {organization.name}
            </Badge>
          </Link>
          <div className="flex items-center gap-3">
            <span className="hidden text-sm text-muted-foreground sm:inline">{user.email}</span>
            <Button variant="outline" size="sm" onClick={handleLogout}>
              <LogOut className="h-4 w-4" />
              Sign out
            </Button>
          </div>
        </div>
      </header>

      <section className="mx-auto w-full max-w-5xl space-y-6 px-6 py-10">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Welcome, {user.full_name}</h1>
          <p className="text-sm text-muted-foreground">
            Organization slug: <code className="font-mono">{organization.slug}</code>
          </p>
        </div>

        <Card>
          <CardHeader>
            <CardTitle className="text-base">Authenticated Identity &amp; Access</CardTitle>
            <CardDescription>
              Loaded directly from the backend via <code>/api/v1/auth/me</code>.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            <div className="space-y-1.5">
              <p className="text-xs font-medium uppercase tracking-wide text-muted-foreground">
                Roles
              </p>
              <div className="flex flex-wrap gap-2">
                {user.roles.map((role) => (
                  <Badge key={role}>{role}</Badge>
                ))}
              </div>
            </div>
            <div className="space-y-1.5">
              <p className="text-xs font-medium uppercase tracking-wide text-muted-foreground">
                Permissions
              </p>
              <div className="flex flex-wrap gap-2">
                {user.permissions.map((perm) => (
                  <Badge key={perm} variant="secondary" className="font-mono">
                    {perm}
                  </Badge>
                ))}
              </div>
            </div>
          </CardContent>
        </Card>

        <div className="grid gap-4 sm:grid-cols-2">
          <Card>
            <CardHeader>
              <Users className="h-5 w-5 text-muted-foreground" />
              <CardTitle className="text-base">Users &amp; RBAC</CardTitle>
              <CardDescription>
                Manage tenant users, role assignments, and RLS policies (Phase 2).
              </CardDescription>
            </CardHeader>
            <CardContent>
              <Badge variant="outline">Planned</Badge>
            </CardContent>
          </Card>
          <Card>
            <CardHeader>
              <FileText className="h-5 w-5 text-muted-foreground" />
              <CardTitle className="text-base">Documents</CardTitle>
              <CardDescription>
                PDF upload, PyMuPDF extraction, chunking, and embeddings (Phases 3–4).
              </CardDescription>
            </CardHeader>
            <CardContent>
              <Badge variant="outline">Planned</Badge>
            </CardContent>
          </Card>
          <Card>
            <CardHeader>
              <MessageSquareText className="h-5 w-5 text-muted-foreground" />
              <CardTitle className="text-base">AI Chat</CardTitle>
              <CardDescription>
                Permission-aware RAG answers with document and page citations (Phases 5–6).
              </CardDescription>
            </CardHeader>
            <CardContent>
              <Badge variant="outline">Planned</Badge>
            </CardContent>
          </Card>
          <Card>
            <CardHeader>
              <ScrollText className="h-5 w-5 text-muted-foreground" />
              <CardTitle className="text-base">Audit Logs</CardTitle>
              <CardDescription>
                View authentication, document access, and admin events (Phase 6).
              </CardDescription>
            </CardHeader>
            <CardContent>
              <Badge variant="outline">Planned</Badge>
            </CardContent>
          </Card>
        </div>
      </section>
    </main>
  );
}
