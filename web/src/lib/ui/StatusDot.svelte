<script lang="ts">
let { tone }: { tone: "good" | "warn" | "bad" | "off" } = $props();
</script>

<span class="dot {tone}" aria-hidden="true"></span>

<style>
  .dot {
    display: inline-block;
    flex: none;
    width: 8px;
    height: 8px;
    border-radius: 50%;
  }
  .good {
    background: var(--good);
  }
  .warn {
    background: var(--warn);
  }
  .bad {
    background: var(--bad);
  }
  .off {
    background: var(--muted);
    opacity: 0.6;
  }
</style>
