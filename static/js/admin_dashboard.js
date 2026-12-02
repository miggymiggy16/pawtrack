if (pawCharts()) {
  pawChart('cMonthly','bar',PAW_DASH.labels,PAW_DASH.vaccinations,{label:'Vaccinations'});
  const S = PAW_DASH.status;
  pawChart('cStatus','doughnut',Object.keys(S),Object.values(S));
}
/* mobile-only charts */
if (window.matchMedia('(max-width: 700px)').matches && typeof Chart !== 'undefined') {
  const ML = PAW_DASH.labels, MV = PAW_DASH.vaccinations;
  Chart.defaults.font.family = 'Poppins, sans-serif';
  new Chart(document.getElementById('mMonthly'), {type:'bar', data:{labels:ML, datasets:[{data:MV, backgroundColor:['#8FB4F4','#2E5FD0','#1E40AF','#7EA6F0','#1E40AF','#8FB4F4'], borderRadius:5, barPercentage:0.62}]}, options:{plugins:{legend:{display:false}},scales:{x:{grid:{display:false},ticks:{color:'#9AA6B2',font:{size:9}}},y:{beginAtZero:true,grid:{color:'rgba(0,0,0,.06)'},ticks:{color:'#9AA6B2',font:{size:10},stepSize:1}}},maintainAspectRatio:false,responsive:true}});
  const S = PAW_DASH.status;
  new Chart(document.getElementById('mStatus'), {type:'doughnut', data:{labels:Object.keys(S), datasets:[{data:Object.values(S), backgroundColor:['#2E5FD0','#8FB4F4','#1E40AF','#C9D8F5'], borderWidth:0}]}, options:{cutout:'64%',plugins:{legend:{display:false}},maintainAspectRatio:false,responsive:true}});
  const leg = document.getElementById('mLegend');
  if (leg) { Object.entries(S).forEach(function(e,i){ var colors=['#2E5FD0','#8FB4F4','#1E40AF','#C9D8F5']; leg.insertAdjacentHTML('beforeend','<span class="m-lgi"><i style="background:'+colors[i%4]+'"></i>'+e[0]+'</span>'); }); }
}

/* ===== Clinic / Sales overview switcher ===== */
(function () {
  var tabs = Array.prototype.slice.call(document.querySelectorAll('[data-overview]'));
  var panels = Array.prototype.slice.call(document.querySelectorAll('[data-overview-panel]'));
  var salesReady = false;

  function drawProfit(id, labels, revenue, profit) {
    var el = document.getElementById(id);
    if (!el || typeof Chart === 'undefined' || !labels.length) return;
    var theme = typeof pawTheme === 'function' ? pawTheme() : 'dark';
    var ui = (typeof PAW_UI !== 'undefined') ? PAW_UI[theme] : {text:'#DCEAFF',grid:'rgba(255,255,255,.14)',line:'#AFCDF5',fill:'rgba(175,205,245,.25)'};
    new Chart(el, {
      type: 'bar',
      data: { labels: labels, datasets: [
        {label:'Revenue', data:revenue, backgroundColor:ui.line, borderRadius:6},
        {label:'Profit', data:profit, backgroundColor:ui.fill, borderRadius:6}]},
      options: {responsive:true, maintainAspectRatio:false,
        plugins:{legend:{display:true, position:'bottom'}},
        scales:{y:{beginAtZero:true, ticks:{precision:0}}, x:{grid:{display:false}}}}
    });
  }

  function drawSales() {
    if (salesReady || !window.PAW_DASH || !PAW_DASH.sales || typeof pawCharts !== 'function' || !pawCharts()) return;
    var S = PAW_DASH.sales;
    pawChart('cSalesMonthly', 'bar', S.labels, S.revenue, {label:'Revenue'});
    pawChart('cSalesDaily', 'bar', S.daily_labels, S.daily_revenue, {label:'Revenue'});
    pawChart('cSalesPay', 'doughnut', Object.keys(S.payments), Object.values(S.payments));
    drawProfit('cSalesProfit', S.profit_labels, S.revenue, S.profit);
    if (window.matchMedia('(max-width:700px)').matches) {
      pawChart('mSalesMonthly', 'bar', S.labels, S.revenue, {label:'Revenue'});
      pawChart('mSalesDaily', 'bar', S.daily_labels, S.daily_revenue, {label:'Revenue'});
      pawChart('mSalesPay', 'doughnut', Object.keys(S.payments), Object.values(S.payments));
      drawProfit('mSalesProfit', S.profit_labels, S.revenue, S.profit);
      var leg = document.getElementById('mSalesPayLegend');
      if (leg) {
        var colors = ['#2E5FD0','#8FB4F4','#1E40AF','#7EA6F0','#C9D8F5'];
        Object.keys(S.payments).forEach(function (k, i) {
          leg.insertAdjacentHTML('beforeend', '<span class="m-lgi"><i style="background:' + colors[i % colors.length] + '"></i>' + k + '</span>');
        });
      }
    }
    salesReady = true;
  }

  function resizeSales() {
    ['cSalesMonthly','cSalesDaily','cSalesProfit','cSalesPay','mSalesMonthly','mSalesDaily','mSalesProfit','mSalesPay'].forEach(function (id) {
      var el = document.getElementById(id);
      var chart = (el && typeof Chart !== 'undefined') ? Chart.getChart(el) : null;
      if (chart) chart.resize();
    });
  }

  tabs.forEach(function (btn) {
    btn.addEventListener('click', function () {
      var view = this.getAttribute('data-overview');
      tabs.forEach(function (b) {
        var on = b === btn;
        b.classList.toggle('on', on);
        b.setAttribute('aria-pressed', on ? 'true' : 'false');
      });
      panels.forEach(function (p) { p.hidden = p.getAttribute('data-overview-panel') !== view; });
      if (view === 'sales') { drawSales(); setTimeout(resizeSales, 0); }
    });
  });
})();
