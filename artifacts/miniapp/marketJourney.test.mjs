import test from "node:test";
import assert from "node:assert/strict";
import { assetSymbol, filterStories, personalNewsMatches } from "./src/marketJourney.ts";

test("match aliases once without converting instruments for pricing", () => {
  const overview = {watchlist: ["btc", "BRK.B", "SPY"], portfolio: [{ticker: "BRK-B"}]};
  const story = {analysis: {ticker: "BTC-USD", affected_assets: ["BTC", "BRK-B", "^GSPC", "BRK.A", "NULL"]}};
  assert.deepEqual(personalNewsMatches(story, overview), [
    {symbol:"BTC-USD", held:false, watched:true, primary:true},
    {symbol:"BRK-B", held:true, watched:true, primary:false}
  ]);
  assert.equal(assetSymbol("BRK.B"), "BRK.B");
  assert.equal(assetSymbol("NULL"), null);
  assert.deepEqual(filterStories([story], "portfolio", overview), [story]);
  assert.deepEqual(filterStories([story], "watchlist", null), []);
  assert.deepEqual(personalNewsMatches({analysis:{ticker:"^GSPC"}}, overview), []);
});
