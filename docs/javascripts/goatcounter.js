// Count visitors per page with GoatCounter (https://www.goatcounter.com).
// GoatCounter uses no cookies, so no cookie banner is needed.
//
// The site uses instant navigation, which loads pages without a browser refresh.
// GoatCounter's automatic counting would then only count the first page,
// so instead each page is counted when Zensical reports a page load.

var goatcounter_code = "richelbilderbeek";
var goatcounter_url = "https://" + goatcounter_code + ".goatcounter.com/count";

window.goatcounter = { no_onload: true };

var goatcounter_script = document.createElement("script");
goatcounter_script.async = true;
goatcounter_script.src = "https://gc.zgo.at/count.js";
goatcounter_script.dataset.goatcounter = goatcounter_url;
document.head.appendChild(goatcounter_script);

function count_this_page() {
  if (window.goatcounter && window.goatcounter.count) {
    window.goatcounter.count({ path: location.pathname });
  } else {
    // count.js has not finished loading yet
    goatcounter_script.addEventListener("load", count_this_page, { once: true });
  }
}

document$.subscribe(count_this_page);
