<script lang="ts">
  // The cases of the abstraction engine: a guard in a component script.
  export let items: number[] = [];

  function totalPrice(items: number[], rate: number): number {
    let total = 0;
    for (const price of items) {
      total += price * rate;
    }
    return Math.round(total * 100) / 100;
  }

  function checkedTotalPrice(items: number[], rate: number): number {
    if (items.length === 0) {
      return 0;
    }
    let total = 0;
    for (const price of items) {
      total += price * rate;
    }
    return Math.round(total * 100) / 100;
  }
</script>

<p>{totalPrice(items, 1.2)} / {checkedTotalPrice(items, 1.2)}</p>
