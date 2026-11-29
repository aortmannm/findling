<script lang="ts">
import { postJson, problem } from "#lib/http.ts";

let code = $state("");
let username = $state("");
let password = $state("");
let repeat = $state("");
let error = $state("");

async function submit(event: SubmitEvent): Promise<void> {
  event.preventDefault();
  if (password !== repeat) {
    error = "The passwords differ.";
    return;
  }
  const response = await postJson("/api/v1/auth/first-run", { code, username, password });
  if (response.ok) location.assign("/account/");
  else error = await problem(response);
}
</script>

<main class="page">
  <h1>Welcome to Recallo</h1>
  <p>
    Create the admin account. The one-time setup code is in the server log, e.g.
    <code>docker compose logs recallo</code>.
  </p>
  <form onsubmit={submit}>
    <label>Setup code <input bind:value={code} autocomplete="off" required /></label>
    <label>User name <input bind:value={username} autocomplete="username" required /></label>
    <label>
      Password (at least 12 characters; a few random words work well)
      <input type="password" bind:value={password} autocomplete="new-password" required minlength="12" />
    </label>
    <label>
      Repeat the password
      <input type="password" bind:value={repeat} autocomplete="new-password" required />
    </label>
    {#if error}<p class="bad">{error}</p>{/if}
    <button type="submit">Create admin</button>
  </form>
</main>
