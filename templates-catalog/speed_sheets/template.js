(function () {
  'use strict';
  const {mount, group, rect, repeat, bands} = window.ACComposition;
  const renderer = mount(({intro, beat, title, kicker, captions}) => {
    const ink='#14131a', tangerine='#ff6428';
    const sheets=repeat(4,i=>group('translate('+(68+(3-i)*(40+90*(1-intro)))+' '+(201+i*43)+')',
      rect(0,0,818,243,[ink,'#a2a1fe','#fff',ink][i])));
    return bands(tangerine,'#14131a')+sheets+
      title(111,505,133,'#fff',732,'start',true)+kicker(94,143,ink,604,'start')+
      captions({x:126,align:'start',width:765,ink:'#fff',sub:'#c7bcff',size:66,dx:-14,dy:-8})+
      repeat(3,i=>rect(70+20*i,1324,10,95+96*beat,['#fff','#a2a1fe',tangerine][i]))+
      rect(71,1758,903,31,tangerine);
  }, true);
  window.setData = renderer.setData;
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = renderer.occupiedRects;
})();
