import Link from "next/link";
import { UtensilsCrossed } from "lucide-react";

export default function NotFound() {
  return (
    <div className="min-h-screen flex items-center justify-center bg-[#FAF8F5] px-4">
      <div className="max-w-md w-full rounded-3xl border border-stone-200 bg-white p-8 text-center shadow-sm space-y-4">
        <div className="h-12 w-12 rounded-2xl bg-orange-50 text-orange-600 flex items-center justify-center mx-auto">
          <UtensilsCrossed className="h-6 w-6" />
        </div>
        <div className="space-y-1.5">
          <h1 className="text-lg font-bold text-stone-900">Page not found</h1>
          <p className="text-xs text-stone-600">
            The page you requested does not exist in Twiggy Genie.
          </p>
        </div>
        <Link
          href="/"
          className="inline-flex items-center justify-center rounded-2xl bg-stone-900 hover:bg-stone-800 text-white text-xs font-semibold px-5 py-2.5 transition"
        >
          Back to Twiggy Genie
        </Link>
      </div>
    </div>
  );
}
