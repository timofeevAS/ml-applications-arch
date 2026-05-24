# Digitraffic is?
**Digitraffic** is an open Finland traffic service that provides machine-readable transport data from Finland: road traffic, railway traffic, and maritime traffic.

In this project, we focus on **road traffic / TMS** — Traffic Measurement System, meaning road measurement stations. These stations are installed on roads and collect data from inductive loops: vehicle passages, speed, direction, lane, vehicle class, etc.

## What we use from Digitraffic

Main endpoints:

```text
GET https://tie.digitraffic.fi/api/tms/v1/stations
GET https://tie.digitraffic.fi/api/tms/v1/stations/{id}/data
GET https://tie.digitraffic.fi/api/tms/v1/sensors
```


## Stations

In our study projects we using next stations:

### Station 21211
Info: https://tie.digitraffic.fi/api/tms/v1/stations/21211
 - Placement: 65°10'28.8"N 25°25'31.6"E (near to Haukipudas)
![21211 google maps](images/21211_google_maps.jpg)
![21211 traffic](images/traffic_plot_21211.png)

### Station 20002
Info: https://tie.digitraffic.fi/api/tms/v1/stations/20002
 - Placement: 60°13'15.2"N 24°38'16.8"E (near to Uusimaa)
 ![20002 google maps](images/20002_google_maps.jpg)
 ![20002 traffic](images/traffic_plot_20002.png)