# References

## Data sets

- European Space Agency and Airbus. *Copernicus DEM GLO-30*. Published as Cloud Optimized GeoTIFFs on AWS Open Data (`copernicus-dem-30m`).
- Google. *GEM-15 v1.1*. Global surface and ground models at 15 m, CC BY 4.0. This dataset is produced by Google. Preprint <https://doi.org/10.31223/X55N75>.
- Federal Office of Topography swisstopo. *swissSURFACE3D Raster* and *swissALTI3D*. Surface and ground models of Switzerland at 0.5 m, free with attribution.
- San Francisco open data. *Building Footprints*, with heights from LiDAR.
- City of New York. *Building Footprints*, with the roof height of each building. NYC Open Data.
- IGN. *BD TOPO*. Buildings of France and its overseas territories with heights.
- Dirección General del Catastro. Buildings of Spain with their number of floors.
- Estonian Land Board. *ETAK*, topographic database of Estonia, with building heights.
- Prefeitura de São Paulo. *GeoSampa*. Buildings with heights.
- 3DBAG, Delft University of Technology and 3DGI. Buildings of the Netherlands with heights from the AHN LiDAR.
- Pesaresi, M., Politis, P. *GHS-BUILT-H R2023A. GHS building height, derived from AW3D30, SRTM30, and Sentinel-2 composite (2018)*. European Commission, Joint Research Centre (JRC), 2023.
- Zhu, X. X. et al. *GlobalBuildingAtlas*. Technical University of Munich. The LoD1 data set is licensed CC BY-NC 4.0.
- Hawker, L. et al. (2022). A 30 m global map of elevation with forests and buildings removed. *Environmental Research Letters*, 17(2), 024016. (FABDEM, the default global DTM of `dtm.from_global`.)

## Methods

- Axelsson, P. (2000). DEM generation from laser scanner data using adaptive TIN models. *International Archives of Photogrammetry and Remote Sensing*, 33(B4), 110-117. (`dtm.from_progressive_tin`.)
- Krauß, T. (2025). Generation of digital terrain models from digital surface models using a watershed transformation approach. *Eleventh International Conference on Remote Sensing and Geoinformation of the Environment*, SPIE 13816. <https://doi.org/10.1117/12.3069130>. (`dtm.from_watershed`.)
- Lallement, D., Lassalle, P., Ott, Y. (2023). Bulldozer, a free open source scalable software for DTM extraction. *ISPRS Archives*, XLVIII-4/W7-2023, 89-94. <https://doi.org/10.5194/isprs-archives-XLVIII-4-W7-2023-89-2023>. (`dtm.from_bulldozer`.)
- Pingel, T. J., Clarke, K. C., McBride, W. A. (2013). An improved simple morphological filter for the terrain classification of airborne LIDAR data. *ISPRS Journal of Photogrammetry and Remote Sensing*, 77, 21-30. <https://doi.org/10.1016/j.isprsjprs.2012.12.002>. (`dtm.from_smrf`.)
- Zhang, K. et al. (2003). A progressive morphological filter for removing nonground measurements from airborne LIDAR data. *IEEE Transactions on Geoscience and Remote Sensing*, 41(4), 872-882. <https://doi.org/10.1109/TGRS.2003.810682>. (`dtm.from_pmf`.)
- Zhang, W. et al. (2016). An easy-to-use airborne LiDAR data filtering method based on cloth simulation. *Remote Sensing*, 8(6), 501. <https://doi.org/10.3390/rs8060501>. (`dtm.from_cloth`.)
- Cochran, W. G. (1954). The combination of estimates from different experiments. *Biometrics*, 10(1), 101-129.
- DerSimonian, R., Laird, N. (1986). Meta-analysis in clinical trials. *Controlled Clinical Trials*, 7(3), 177-188.
- Delaunay, B. (1934). Sur la sphère vide. *Izvestia Akademii Nauk SSSR, Otdelenie Matematicheskikh i Estestvennykh Nauk*, 7, 793-800. (Basis of the TIN interpolation.)

## Companion paper

- Ureña-Pliego, M., Rodríguez-Saiz, J., Núñez-Álvarez, G., Marchamalo-Sacristán, M., González-Rodrigo, B. (2026). A methodology for the automated estimation of footprint-derived seismic behaviour modifiers in building exposure assessment. *Advanced Modeling and Simulation in Engineering Sciences*, 13:3. <https://doi.org/10.1186/s40323-026-00323-y>
