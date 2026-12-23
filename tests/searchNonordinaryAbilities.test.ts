import assert from "node:assert/strict";
import { test } from "node:test";
import { searchNonordinaryAbilities } from "../src/features/nonordinary/lib/searchNonordinaryAbilities";
import type { HorseRecord } from "../src/features/horses/model/types";
import type { NonordinaryBundle, NonordinarySearchInput } from "../src/features/nonordinary/model/types";

test("nonordinary search unions game and official routes and deduplicates aliases", () => {
  const horses = [
    { Gender: "0", HorseId: "r1", legacy_ids: ["official1"], card: { name: "Both", abilityGameId: "10" } },
    { Gender: "0", HorseId: "r2", card: { name: "Game only", abilityGameId: "10" } },
    { Gender: "0", HorseId: "official3", card: { name: "Official only" } },
    { Gender: "0", HorseId: "r4", card: { name: "Different ability", abilityGameId: "20" } }
  ] as HorseRecord[];
  const bundle = {
    races: [],
    abilities: [{ ability_id: "a", ability_name: "Ability", kana: null }],
    stallions: [],
    ability_details: [{ ability_id: "a", detail_id: "d" }],
    condition_rules: [],
    parse_warnings: [],
    ability_stallions: [
      { ability_id: "a", stallion_id: "official1" },
      { ability_id: "a", stallion_id: "r1" },
      { ability_id: "a", stallion_id: "official3" }
    ],
    ability_game_links: [{ ability_id: "a", game_ability_id: "10" }]
  } as unknown as NonordinaryBundle;
  const result = searchNonordinaryAbilities(bundle, horses, { ability_types: [], specialized_condition_only: false, race_id: null, tactics: [], going: [], weather: [] });
  assert.equal(result.length, 1);
  assert.deepEqual(result[0].source_stallions.map((row) => row.horse?.HorseId).sort(), ["official3", "r1", "r2"]);
  delete bundle.ability_game_links;
  const legacy = searchNonordinaryAbilities(bundle, horses, { ability_types: [], specialized_condition_only: false, race_id: null, tactics: [], going: [], weather: [] });
  assert.deepEqual(legacy[0].source_stallions.map((row) => row.horse?.HorseId).sort(), ["official3", "r1"]);
});

test("official ability routes resolve shared IDs and aliases to stallions only", () => {
  const male = { Gender: "0", HorseId: "shared", legacy_ids: ["legacy"], card: { name: "Stallion" } } as HorseRecord;
  const female = { Gender: "1", HorseId: "shared", legacy_ids: ["legacy"], card: { name: "Broodmare" } } as HorseRecord;
  const bundle = {
    races: [],
    abilities: [{ ability_id: "a", ability_name: "Ability", kana: null }],
    stallions: [],
    ability_details: [{ ability_id: "a", detail_id: "d" }],
    condition_rules: [], parse_warnings: [],
    ability_stallions: [{ ability_id: "a", stallion_id: "shared" }, { ability_id: "a", stallion_id: "legacy" }]
  } as unknown as NonordinaryBundle;
  const input: NonordinarySearchInput = { ability_types: [], specialized_condition_only: false, race_id: null, tactics: [], going: [], weather: [] };
  for (const horses of [[male, female], [female, male]]) {
    const results = searchNonordinaryAbilities(bundle, horses, input);
    assert.equal(results.length, 1);
    assert.equal(results[0].source_stallions.length, 1);
    assert.equal(results[0].source_stallions[0].horse, male);
    assert.ok(results.flatMap((row) => row.source_stallions).every((row) => row.horse?.Gender === "0"));
  }
});

test("ability type and specialized condition narrow the search", () => {
  const rule = (detail_id: string, value_text: string) =>
    ({ rule_id: detail_id, detail_id, field: "tactic", operator: "include", value_text });
  const bundle = {
    races: [], stallions: [], parse_warnings: [], ability_stallions: [],
    abilities: [
      { ability_id: "n", ability_name: "N", kana: "a", is_specialized: false },
      { ability_id: "s", ability_name: "S", kana: "b", is_specialized: true }
    ],
    ability_details: [
      { ability_id: "n", detail_id: "n1", detail_index: 1 },
      { ability_id: "s", detail_id: "s1", detail_index: 1 },
      { ability_id: "s", detail_id: "s2", detail_index: 2 }
    ],
    condition_rules: [rule("n1", "逃げ"), rule("s1", "先行"), rule("s2", "逃げ")]
  } as unknown as NonordinaryBundle;
  const find = (patch: Partial<NonordinarySearchInput>) => searchNonordinaryAbilities(bundle, [], {
    ability_types: [], specialized_condition_only: false,
    race_id: null, tactics: [], going: [], weather: [], ...patch
  }).map((row) => row.ability_id);
  assert.deepEqual(find({}), ["n", "s"]);
  assert.deepEqual(find({ ability_types: ["normal"] }), ["n"]);
  assert.deepEqual(find({ ability_types: ["specialized"] }), ["s"]);
  assert.deepEqual(find({ ability_types: ["normal", "specialized"] }), ["n", "s"]);
  // その2 だけが合う特化非凡は「特化条件のみ」で外れる。
  assert.deepEqual(find({ ability_types: ["specialized"], tactics: ["nige"] }), ["s"]);
  assert.deepEqual(find({ specialized_condition_only: true, tactics: ["nige"] }), []);
  assert.deepEqual(find({ specialized_condition_only: true, tactics: ["senko"] }), ["s"]);
});
