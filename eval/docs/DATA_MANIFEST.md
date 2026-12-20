# CERT data manifest (the data itself is not in this repository)

Downloaded 2026-12-19 from CMU KiltHub, "Insider Threat Test Dataset" (figshare article 12841247,
https://kilthub.cmu.edu/articles/dataset/Insider_Threat_Test_Dataset/12841247). License: see SEI_Insider_README.txt
and license.txt inside answers.tar.bz2.

| Folder | What | Source file (figshare id) | Check |
|---|---|---|---|
| cert_answers/answers.tar.bz2 | Official ground truth for all releases (insiders.csv + every malicious event per insider) | answers.tar.bz2 (24857828) | sha256 matches CHECKSUMS-sha256.txt |
| cert_answers/CHECKSUMS-sha256.txt, SEI_Insider_README.txt | Publisher checksums and readme | 24857831, 24860765 | |
| cert_r4.2/ | logon.csv, device.csv (gzipped), LDAP/ monthly role files (tar.gz), psychometric.csv | r4.2.tar.bz2 (24856766, 4.8 GB) | archive sha256 586446b0… matches |
| cert_r5.2/ | same files for r5.2; logon is split into logon_part1-3.csv.gz (each with a header; read and concatenate in order) to stay under a 25 MB transfer limit | r5.2.tar.bz2 (24849938, 11.1 GB) | archive sha256 9a7fadba… matches |

Not kept: http.csv, email.csv and file.csv of r4.2 / r5.2 (about 25 GB uncompressed). The models only use logon
windows, so they are not needed; the malicious http/email/file events are still in the answers file.
The r6.2 logon data the project already used is eval/staging/logon.csv.gz (unchanged).

Insiders per release (answers/insiders.csv): r4.2 70 (scenarios 1/2/3: 30/30/10), r5.2 99 (1/2/3/4: 29/30/10/30),
r6.2 5 (one per scenario 1-5). Total 174.

sha256 of the files in this folder:
```
3a03ec4e0a2cc39fa76d3c12f22323f3ac1ad1b0acc8a199a7b4a37566b245ca  ./cert_answers/CHECKSUMS-sha256.txt
dc23efbbc5ea9c14f2cbcf31f927f39bcfdcdf550d0608650ad7f90d17cbaceb  ./cert_answers/SEI_Insider_README.txt
ed21bf921def01e97326b314f2d1fa77651a945bd31bf513095f8ac7658c9ddd  ./cert_answers/answers.tar.bz2
40c6326ea554b01e9e50329a4ede4f768b8bd2d1ef03340adedc3f9587250658  ./cert_r4.2/LDAP.tar.gz
a86ea53e11a174fe8f9b3e6eda3da1d2733974fe55fe3dc62c4f2a04021fd0d7  ./cert_r4.2/device.csv.gz
edd902c3740f4f8da2ade60a562d93a1b622f0072677eb0e033940bbc4dc5904  ./cert_r4.2/logon.csv.gz
06e44963a2035c55431493e23de1204be104668d8b470dad93f5e90ba2c77a76  ./cert_r4.2/psychometric.csv
aecf111f31f1e931722a490489b128da9efec8b862b5ede84f8756a96f521c9b  ./cert_r5.2/LDAP.tar.gz
a768bc5cf13a8e02db7d40883851f95acf55621f7549e1242fc3efc488ecabd4  ./cert_r5.2/device.csv.gz
9200aa2bc2044a749ea2a60767bcc8c623575ad445f7aca21794795cfd05ce9a  ./cert_r5.2/logon_part1.csv.gz
269d01d1bddfc5597ad8309a7b768b7ddc1828a9f2cc1028f4782a1a6f41baa1  ./cert_r5.2/logon_part2.csv.gz
582f3e333f163a618afa61afd3ae23d70ea2c86993cb8b01c00c2eff275c5bfc  ./cert_r5.2/logon_part3.csv.gz
cb94445ea6d25e5280434589ed5bdf199e375f6e2406e72a880223b06fa2cb0c  ./cert_r5.2/psychometric.csv
```
