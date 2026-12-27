// Wrapper around `react-scripts build`.
//
// Transformers.js (browser bundle) contains a dead-code `Object(import.meta)`
// expression that webpack reports as a "Critical dependency" warning, even
// though the library notes it is safe to ignore in browser builds. CRA turns
// warnings into build failures when CI=true (common on hosting providers), so
// run the same build with CI disabled for warning-as-error purposes.
process.env.CI = "false";
require("react-scripts/scripts/build");
