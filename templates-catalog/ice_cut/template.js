(function () {
  'use strict';
  const {mount, path, line, group, bands} = window.ACComposition;
  const renderer = mount(({intro, title, kicker, captions}) => {
    const blue='#183c81',snow='#efffff';
    const slope=path('M0 0H1080V286L0 634Z','#b0ebff');
    return bands(snow,blue)+slope+
      group('rotate(-17 540 355)',title(527,356,211,blue,832,'middle',true))+
      group('translate('+(100*(1-intro))+' 0)',line('M0 591L1080 244M0 615L1080 268',blue,6))+
      kicker(984,581,blue,526,'end')+captions({size:85,sub:'#adebff',dx:-20,dy:7})+
      path('M0 1920L1080 1685V1920Z','#b0ebff')+line('M0 1870L1080 1640',snow,5);
  }, true);
  window.setData = renderer.setData;
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = renderer.occupiedRects;
})();
