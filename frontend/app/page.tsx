import { ConnectionCheck } from "./connection-check";

export default function Home() {
  return (
    <main className="mx-auto max-w-xl p-8">
      <h1 className="text-2xl font-bold">Twiggy Genie</h1>
      <p className="mt-2">The app is being built. This page checks that the website can reach the backend.</p>
      <ConnectionCheck />
    </main>
  );
}
