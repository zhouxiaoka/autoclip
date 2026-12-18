(function () {
  'use strict';
  const {mount, path, group, wash} = window.ACComposition;
  const renderer = mount(({beat, title, kicker, captions}) => {
    const ember='#ff703c',coal='#160f12';
    const fracture='M-30 1162L227 1210L402 1166L681 1297L862 1216L1120 1258V1930H-30Z';
    return wash(coal,.72)+kicker(91,140,ember,604,'start')+
      title(86,320,154,'#fff3db',826,'start',true)+
      group('translate(0 '+(-5-16*beat)+')',path(fracture,ember))+
      path(fracture,coal)+path('M225 1211L406 1313L490 1232L648 1282L402 1166Z','#472126')+
      captions({x:111,align:'start',y:1426,sub:ember,size:76})+
      path('M538 1920L991 1740L868 1854L1080 1791V1920Z','#381e22');
  }, false);
  window.setData = renderer.setData;
  window.renderFrame = renderer.renderFrame;
  window.occupiedRects = renderer.occupiedRects;
})();
