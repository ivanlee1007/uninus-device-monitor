"use strict";
// Explicit durable selections for pre-existing inventory/authority fixtures.
// This is not discovery from hass.states and does not modify Card behavior.
const selectedIds = ["sensor.temp", "sensor.temperature", "sensor.gateway", "switch.pump", "sensor.weather", "sensor.missing", "sensor.orphan"];
const selectedKey = id => `registry:fixture:${id}`;
const selectedMonitoring = (ids = selectedIds) => ({schema_version:2,revision:1,available:true,error:null,confirmed:true,entities:ids.map(entity_id=>({key:selectedKey(entity_id),registry_id:`fixture:${entity_id}`,entity_id,name:entity_id,device_id:null,source_domains:["mqtt"],missing:false,disabled:false,tombstoned:false}))});
const actionServices = () => ({services:[{service:"persistent_notification.create",name:"Persistent notification",description:"Fixture registered service",fields:{},target:{},schema_checked:true,supports_response:"none"}]});
module.exports = { selectedIds, selectedKey, selectedMonitoring, actionServices };
