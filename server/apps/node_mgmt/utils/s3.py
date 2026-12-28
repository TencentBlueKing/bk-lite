"""节点管理原文件接口，保留既有导入路径。"""

from apps.rpc import object_store

jetstream_connection = object_store.jetstream_connection
upload_file_to_s3 = object_store.upload_file_to_s3
download_file_by_s3 = object_store.download_file_by_s3
stream_download_file_by_s3 = object_store.stream_download_file_by_s3
delete_s3_file = object_store.delete_s3_file
delete_s3_files = object_store.delete_s3_files
list_s3_files = object_store.list_s3_files
