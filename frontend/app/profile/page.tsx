"use client";

import { useEffect, useState } from "react";
import { AppHeader } from "@/components/AppHeader";
import { useRequireLogin } from "@/components/useAuth";
import { api } from "@/lib/api";
import { errorText } from "@/lib/errors";
import { ALLERGENS, CITIES, DIETS, type Profile } from "@/lib/types";

export default function ProfilePage() {
  useRequireLogin();
  const [profile, setProfile] = useState<Profile | null>(null);
  const [status, setStatus] = useState<{ ok: boolean; text: string } | null>(null);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    api<Profile>("/api/profile")
      .then(setProfile)
      .catch(() => setStatus({ ok: false, text: "Could not load your profile." }));
  }, []);

  async function save(e: React.FormEvent) {
    e.preventDefault();
    if (!profile) return;
    setSaving(true);
    setStatus(null);
    try {
      setProfile(await api<Profile>("/api/profile", { method: "PUT", json: { ...profile, address: profile.address?.trim() || null } }));
      setStatus({ ok: true, text: "Saved." });
    } catch (err) {
      setStatus({ ok: false, text: errorText(err, "Could not save. Check your city and other details.") });
    } finally {
      setSaving(false);
    }
  }

  const update = (change: Partial<Profile>) => setProfile((p) => (p ? { ...p, ...change } : p));

  return (
    <div className="min-h-full">
      <AppHeader />
      <main className="mx-auto max-w-lg p-4">
        <h1 className="text-xl font-semibold">Profile</h1>
        <p className="text-sm text-stone-700">Genie and the server use these on every order.</p>
        {!profile ? (
          <p className="mt-4">{status?.text ?? "Loading…"}</p>
        ) : (
          <form onSubmit={save} className="mt-4 space-y-4">
            <div>
              <label htmlFor="diet" className="block text-sm font-medium">
                Diet
              </label>
              <select id="diet" value={profile.diet} onChange={(e) => update({ diet: e.target.value })} className="mt-1 w-full rounded border border-stone-300 bg-white px-3 py-2">
                {DIETS.map((d) => (
                  <option key={d} value={d}>
                    {d}
                  </option>
                ))}
              </select>
            </div>
            <fieldset>
              <legend className="text-sm font-medium">Allergens</legend>
              <div className="mt-1 grid grid-cols-2 gap-1">
                {ALLERGENS.map((a) => (
                  <label key={a} className="flex items-center gap-2 text-sm">
                    <input
                      type="checkbox"
                      checked={profile.allergens.includes(a)}
                      onChange={(e) =>
                        update({ allergens: e.target.checked ? [...profile.allergens, a] : profile.allergens.filter((x) => x !== a) })
                      }
                    />
                    {a.replace("_", " ")}
                  </label>
                ))}
              </div>
            </fieldset>
            <div>
              <label htmlFor="city" className="block text-sm font-medium">
                City
              </label>
              <select id="city" value={profile.city} onChange={(e) => update({ city: e.target.value })} className="mt-1 w-full rounded border border-stone-300 bg-white px-3 py-2">
                {CITIES.map((c) => (
                  <option key={c} value={c}>
                    {c}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label htmlFor="budget" className="block text-sm font-medium">
                Default budget (₹)
              </label>
              <input
                id="budget"
                type="number"
                min={1}
                step={1}
                required
                value={profile.default_budget}
                onChange={(e) => update({ default_budget: Number(e.target.value) })}
                className="mt-1 w-full rounded border border-stone-300 px-3 py-2"
              />
            </div>
            <div>
              <label htmlFor="address" className="block text-sm font-medium">
                Delivery address
              </label>
              <textarea
                id="address"
                rows={2}
                maxLength={500}
                value={profile.address ?? ""}
                onChange={(e) => update({ address: e.target.value })}
                className="mt-1 w-full rounded border border-stone-300 px-3 py-2"
              />
            </div>
            {status && (
              <p role={status.ok ? "status" : "alert"} className={status.ok ? "text-green-800" : "text-red-800"}>
                {status.text}
              </p>
            )}
            <button type="submit" disabled={saving} className="rounded bg-orange-700 px-4 py-2 font-medium text-white hover:bg-orange-800 disabled:bg-stone-400">
              {saving ? "Saving…" : "Save"}
            </button>
          </form>
        )}
      </main>
    </div>
  );
}
